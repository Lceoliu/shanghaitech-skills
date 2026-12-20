"""Local, single-user GenAI adapter: Responses, Chat Completions and files."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
from contextlib import closing

import requests
from flask import Flask, Response, request
from playwright.sync_api import Error, sync_playwright
from werkzeug.serving import make_server

import genai
from dialogue import Tools, attachment, ident, normalize
from wire import chat_chunks, chat_result, events

DEFAULT_MODEL = "DeepSeek-V4.1-Flash"
GENERATION_ERRORS = (Error, RuntimeError, ValueError, KeyError, TypeError)


def error(message, status, kind="invalid_request_error"):
    return {"error": {"message": message, "type": kind, "code": status}}, status


def create_app(key, names, generate, *, codex=False):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
    models = {name: {"object": "model", "id": name, "created": 0, "owned_by": "shanghaitech"}
              for name in names}
    files = {}
    saved = {}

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

    @app.post("/v1/files")
    def upload():
        upload = request.files.get("file")
        if not upload or not upload.filename:
            return error("需要 multipart/form-data 的 file 字段。", 400)
        try:
            doc = attachment(upload.filename, upload.read())
        except ValueError as exc:
            return error(str(exc), 400)
        size = len(doc["buffer"])
        if sum(meta["bytes"] for meta, _ in files.values()) + size > 64 * 1024 * 1024:
            return error("本机临时文件合计上限 64 MiB，请先删除不再使用的文件。", 413)
        fid = ident("file-")
        meta = {"id": fid, "object": "file", "filename": doc["name"], "bytes": size,
                "created_at": int(time.time()), "purpose": request.form.get("purpose", "user_data"),
                "status": "processed"}
        files[fid] = meta, doc
        return meta

    @app.get("/v1/files")
    def list_files():
        return {"object": "list", "data": [meta for meta, _ in files.values()], "has_more": False}

    @app.route("/v1/files/<fid>", methods=["GET", "DELETE"])
    @app.get("/v1/files/<fid>/content", defaults={"content": True})
    def file_item(fid, content=False):
        if fid not in files:
            return error("文件不存在。", 404)
        if request.method == "DELETE":
            del files[fid]
            return {"object": "file", "id": fid, "deleted": True}
        meta, doc = files[fid]
        if content:
            return Response(doc["buffer"], mimetype="application/octet-stream")
        return meta

    @app.route("/v1/responses/<rid>", methods=["GET", "DELETE"])
    def stored(rid):
        if rid not in saved:
            return error("响应不存在、已过期或未保存。", 404)
        if request.method == "DELETE":
            del saved[rid]
            return {"id": rid, "object": "response.deleted", "deleted": True}
        return saved[rid][0]

    @app.post("/v1/responses")
    @app.post("/v1/chat/completions")
    def answer():
        chat = request.path.endswith("/completions")
        data = request.get_json(silent=True)
        field = "messages" if chat else "input"
        if not isinstance(data, dict) or field not in data or not isinstance(data.get("model"), str):
            return error(f"需要 model 和 {field}。", 400)
        model = data["model"]
        if model not in models:
            return error("模型未开放，请查询 /v1/models。", 404)
        if data.get("n", 1) != 1 or data.get("background"):
            return error("仅支持单次同步生成或 SSE。", 400)
        if ((data.get("response_format") or {}).get("type", "text") != "text" or
                ((data.get("text") or {}).get("format") or {}).get("type", "text") != "text"):
            return error("仅支持文本输出。", 400)
        rid = data.get("previous_response_id")
        if rid and rid not in saved:
            return error("previous_response_id 无效或已过期。", 404)
        docs = []
        try:
            history = saved[rid][1].copy() if rid else []
            fresh = normalize(data[field], files, docs)
            history.extend(fresh)
            pending = set()
            for item in history:
                if item.get("type") == "function_call":
                    pending.add(item["call_id"])
                elif item.get("type") == "function_call_output":
                    if item["call_id"] not in pending:
                        return error("工具结果没有对应的调用，或该结果已经提交。", 400)
                    pending.remove(item["call_id"])
            turns = history
            if data.get("instructions"):
                turns = [{"role": "system", "content": data["instructions"]}, *history]
            tools = Tools(data, codex)
            prompt = tools.prompt(turns)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return error(str(exc) if isinstance(exc, ValueError) else "输入或工具结构无效。", 400)

        def produce():
            result = generate(model, prompt, docs) if docs else generate(model, prompt)
            deltas = iter((result,)) if isinstance(result, str) else iter(result)
            for seq, event in enumerate(events(data, tools.decode(deltas))):
                if event["type"] == "response.completed" and not chat and data.get("store", True):
                    completed = event["response"]
                    past = history.copy()
                    for item in completed["output"]:
                        if item["type"] == "function_call":
                            past.append(item)
                        else:
                            past.append({"role": "assistant", "content": item["content"][0]["text"]})
                    if len(saved) >= 32:
                        del saved[next(iter(saved))]
                    saved[completed["id"]] = completed, past
                yield {**event, "sequence_number": seq}

        if not data.get("stream"):
            try:
                response = next(e["response"] for e in produce() if e["type"] == "response.completed")
                return chat_result(response) if chat else response
            except GENERATION_ERRORS as exc:
                return error(f"GenAI {type(exc).__name__}，请核对官网记录，不要自动重试。", 502, "api_error")

        def stream():
            source = chat_chunks(produce()) if chat else produce()
            initial = None
            sequence = 0
            try:
                for sequence, event in enumerate(source):
                    if event.get("type") == "response.created":
                        initial = event["response"]
                    prefix = "" if chat else f"event: {event['type']}\n"
                    yield prefix + "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                if chat:
                    yield "data: [DONE]\n\n"
            except GENERATION_ERRORS as exc:
                issue = {"type": "error", "code": "upstream_error",
                         "message": f"GenAI {type(exc).__name__}，请核对官网记录。"}
                if chat:
                    yield "data: " + json.dumps({"error": issue}) + "\n\n"
                elif initial:
                    failed = dict(initial, status="failed",
                                  error={"code": "server_error", "message": issue["message"]})
                    body = {"type": "response.failed", "response": failed, "sequence_number": sequence + 1}
                    yield "event: response.failed\ndata: " + json.dumps(body) + "\n\n"
                else:
                    yield "event: error\ndata: " + json.dumps(issue) + "\n\n"

        return Response(stream(), mimetype="text/event-stream",
                        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    return app


def codex_command(url, model, args):
    provider = ('{name="ShanghaiTech GenAI",base_url="' + url + '",env_key="SKD_LOCAL_API_KEY",'
                'wire_api="responses",supports_websockets=false,request_max_retries=0,stream_max_retries=0}')
    return ["codex", "-c", "model_providers.skdgenai=" + provider,
            "-c", 'model_provider="skdgenai"', "-m", model, *args]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=["chrome", "msedge", "chromium"], default="chrome")
    parser.add_argument("--port", type=int, help="default: 8765 for a server; random for --run")
    access = parser.add_mutually_exclusive_group()
    access.add_argument("--model", action="append", help="enable this exact model; repeatable")
    access.add_argument("--all-models", action="store_true", help="include metered and off-campus models")
    launch = parser.add_mutually_exclusive_group()
    launch.add_argument("--run", nargs=argparse.REMAINDER, help="run an Agent with a temporary local API key")
    launch.add_argument("--codex", nargs=argparse.REMAINDER, help="launch Codex CLI via Responses")
    args = parser.parse_args()
    if args.run == []:
        parser.error("--run 后需要一个命令")
    codex = args.codex is not None
    child_mode = codex or args.run is not None
    key = secrets.token_urlsafe(32) if child_mode else os.getenv("SKD_GENAI_KEY")
    if not re.fullmatch(r"[A-Za-z0-9_-]{24,}", key or ""):
        parser.error("请设置随机 SKD_GENAI_KEY（至少 24 个字母、数字、- 或 _），或用 --run 启动应用。")
    port = args.port if args.port is not None else (0 if child_mode else 8765)
    with sync_playwright() as pw:
        channel = None if args.channel == "chromium" else args.channel
        with closing(pw.chromium.launch(channel=channel)) as browser:
            page = browser.new_page(locale="zh-CN")
            genai.open_dialogue(page)
            available = genai.models(page)["models"]
            enabled = available if args.all_models else args.model or [DEFAULT_MODEL]
            if not set(enabled).issubset(available):
                parser.error("模型不可用。官网可选：" + "、".join(available))
            app = create_app(key, enabled, lambda *a: genai.stream_reply(page, *a), codex=codex)
            # One local worker owns Playwright. Requests cannot interleave in the same tab.
            with make_server("127.0.0.1", port, app, threaded=False) as server:
                url = f"http://127.0.0.1:{server.server_port}/v1"
                print(f"{url} | {', '.join(enabled)}", file=sys.stderr, flush=True)
                if not child_mode:
                    server.serve_forever()
                    return 0
                default = DEFAULT_MODEL if DEFAULT_MODEL in enabled else enabled[0]
                env = dict(os.environ, OPENAI_BASE_URL=url, OPENAI_API_KEY=key, OPENAI_MODEL=default)
                env.pop("SKD_GENAI_KEY", None)
                command = args.run
                if codex:
                    env["SKD_LOCAL_API_KEY"] = key
                    command = codex_command(url, default, args.codex)
                with subprocess.Popen(command, env=env) as child:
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
