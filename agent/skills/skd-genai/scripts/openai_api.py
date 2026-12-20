"""Single-user, loopback-only OpenAI Chat Completions adapter for ShanghaiTech GenAI."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import uuid
from contextlib import closing
from typing import Literal

import requests
from flask import Flask, Response, request
from playwright.sync_api import Error, sync_playwright
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from werkzeug.serving import make_server

import genai

DEFAULT_MODEL = "DeepSeek-V4.1-Flash"


class TextPart(BaseModel):
    type: Literal["text"]
    text: str


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system", "developer", "user", "assistant"]
    content: str | list[TextPart]

    def text(self):
        if isinstance(self.content, str):
            return self.content
        return "\n".join(part.text for part in self.content)


class Chat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str
    messages: list[Message] = Field(min_length=1)
    stream: bool = False
    n: Literal[1] = 1
    stream_options: dict[str, bool] | None = None

    def prompt(self):
        last = self.messages[-1]
        if last.role != "user" or not last.text().strip():
            raise ValueError("最后一条消息必须是非空的 user 文本。")
        if len(self.messages) == 1:
            return last.text()
        # The web UI has one text field, not a privileged system-message channel.
        turns = [{"role": m.role, "content": m.text()} for m in self.messages]
        return "以下是对话上下文，请只回复最后一条 user 消息。\n" + json.dumps(turns, ensure_ascii=False)


def complete(page, model, prompt):
    # Reload the dialogue view for each independent request, retaining only site login.
    page.goto(genai.ORIGIN + "/dialogue", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入对话内容").wait_for()
    genai.models(page, model)
    return genai.send_turn(page, prompt, model, 0)["answer"]


def error(message, status, kind="invalid_request_error"):
    return {"error": {"message": message, "type": kind, "code": status}}, status


def create_app(key, names, generate):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    models = {name: {"object": "model", "id": name, "created": 0, "owned_by": "shanghaitech"}
              for name in names}

    @app.before_request
    def authorize():
        auth = request.headers.get("Authorization", "").encode()
        if not secrets.compare_digest(auth, f"Bearer {key}".encode()):
            return error("需要本机服务的 Bearer Key。", 401, "authentication_error")

    @app.get("/v1/models")
    def list_models():
        return {"object": "list", "data": list(models.values())}

    @app.get("/v1/models/<name>")
    def get_model(name):
        return models.get(name) or error("模型未开放。", 404)

    @app.post("/v1/chat/completions")
    def chat():
        try:
            data = Chat.model_validate_json(request.get_data())
            prompt = data.prompt()
        except ValidationError as exc:
            issue = exc.errors(include_input=False)[0]
            field = ".".join(map(str, issue["loc"]))
            return error(f"{field}: {issue['msg']}", 400)
        except ValueError as exc:
            return error(str(exc), 400)
        if data.model not in models:
            return error("模型未开放，请查询 /v1/models。", 404)
        event = {"id": "chatcmpl-" + uuid.uuid4().hex, "created": int(time.time()), "model": data.model}
        try:
            answer = generate(data.model, prompt)
        except (Error, RuntimeError, ValueError) as exc:
            return error(f"GenAI {type(exc).__name__}，请核对官网记录，不要自动重试。", 502, "api_error")
        if not data.stream:
            return {**event, "object": "chat.completion", "choices": [{
                "index": 0, "message": {"role": "assistant", "content": answer}, "finish_reason": "stop"
            }]}

        def events():
            for delta, finish in [({"role": "assistant"}, None), ({"content": answer}, None), ({}, "stop")]:
                chunk = {**event, "object": "chat.completion.chunk",
                         "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                yield "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"
            yield "data: [DONE]\n\n"

        return Response(events(), mimetype="text/event-stream")

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=["chrome", "msedge", "chromium"], default="chrome")
    parser.add_argument("--port", type=int, help="default: 8765 for a server; random for --run")
    access = parser.add_mutually_exclusive_group()
    access.add_argument("--model", action="append", help="enable this exact model; repeatable")
    access.add_argument("--all-models", action="store_true", help="include metered and off-campus models")
    parser.add_argument("--run", nargs=argparse.REMAINDER, help="run an Agent with a temporary local API key")
    args = parser.parse_args()
    if args.run == []:
        parser.error("--run 后需要一个命令")
    key = secrets.token_urlsafe(32) if args.run else os.getenv("SKD_GENAI_KEY")
    if not re.fullmatch(r"[A-Za-z0-9_-]{24,}", key or ""):
        parser.error("请设置随机 SKD_GENAI_KEY（至少 24 个字母、数字、- 或 _），或用 --run 启动应用。")
    port = args.port if args.port is not None else (0 if args.run else 8765)
    with sync_playwright() as pw:
        channel = None if args.channel == "chromium" else args.channel
        with closing(pw.chromium.launch(channel=channel)) as browser:
            page = browser.new_page(locale="zh-CN")
            genai.open_dialogue(page)
            available = genai.models(page)["models"]
            enabled = available if args.all_models else args.model or [DEFAULT_MODEL]
            if not set(enabled).issubset(available):
                parser.error("模型不可用。官网可选：" + "、".join(available))
            app = create_app(key, enabled, lambda model, prompt: complete(page, model, prompt))
            # One local worker owns Playwright. Requests cannot interleave in the same tab.
            with make_server("127.0.0.1", port, app, threaded=False) as server:
                url = f"http://127.0.0.1:{server.server_port}/v1"
                print(f"{url} | {', '.join(enabled)}", file=sys.stderr, flush=True)
                if not args.run:
                    server.serve_forever()
                    return 0
                default = DEFAULT_MODEL if DEFAULT_MODEL in enabled else enabled[0]
                env = dict(os.environ, OPENAI_BASE_URL=url, OPENAI_API_KEY=key, OPENAI_MODEL=default)
                env.pop("SKD_GENAI_KEY", None)
                with subprocess.Popen(args.run, env=env) as child:
                    server.timeout = 0.5
                    while child.poll() is None:
                        server.handle_request()
                    return child.returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Error, requests.RequestException) as exc:
        sys.exit(f"GenAI 启动失败（{type(exc).__name__}），请检查浏览器和 IDS 登录。")
    except RuntimeError as exc:
        sys.exit(str(exc))
