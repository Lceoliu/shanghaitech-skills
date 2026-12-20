"""Use the ShanghaiTech GenAI text chat in a fresh, temporary browser."""

import argparse
import json
import re
import sys
from pathlib import Path
from contextlib import closing
from urllib.parse import urlsplit

ORIGIN = "https://genai.shanghaitech.edu.cn"
MODEL = "main .contit .ant-select-selection-selected-value"
HISTORY = "main .chat-history"


def open_dialogue(page):
    from skd_login.core import SKDLoginClient

    # Establish the application's intended landing page before the SSO callback.
    page.goto(ORIGIN + "/dialogue", wait_until="domcontentloaded")
    page.get_by_role("button", name="统一身份认证登录").wait_for()
    with closing(SKDLoginClient(max_retries=1)) as client:
        if not client.restore_or_login():
            raise RuntimeError("IDS 登录未完成，请在本机检查账号或验证提示。")
        # GenAI expects a top-level SSO navigation, not a CAS form POST.
        response = client.session.get(
            ORIGIN + "/htk/user/login",
            headers={"Origin": None, "Content-Type": None},
            timeout=30,
        )
        target = urlsplit(response.url)
        if response.status_code != 200 or (target.scheme, target.netloc) != (
            "https", "genai.shanghaitech.edu.cn"
        ):
            raise RuntimeError(f"GenAI 统一认证未完成（HTTP {response.status_code}）。")
        # Let the official front end consume its own return URL. Never log it.
        with page.expect_response(lambda res: res.url.startswith(ORIGIN + "/htk/user/info/")) as login:
            page.goto(response.url, wait_until="domcontentloaded")
        if not login.value.ok or not login.value.json().get("success"):
            raise RuntimeError("GenAI 未确认登录，请在官网检查账号状态。")
    page.get_by_placeholder("请输入对话内容").wait_for()
    page.locator(MODEL).wait_for()


def models(page, requested=None):
    picker = page.locator("main .contit").get_by_role("combobox")
    picker.click()
    options = page.get_by_role("option")
    options.first.wait_for()
    names = [text.strip() for text in options.all_text_contents()]
    if requested and requested not in names:
        raise RuntimeError("所选模型不可用，未发送。可选模型：" + "、".join(names))
    if requested and requested != page.locator(MODEL).inner_text().strip():
        page.get_by_role("option", name=requested, exact=True).click()
        page.locator(MODEL).filter(has_text=re.compile(rf"^\s*{re.escape(requested)}\s*$")).wait_for()
    else:
        page.keyboard.press("Escape")
    return {
        "models": names,
        "selected": page.locator(MODEL).inner_text().strip(),
        "notice": page.locator("main .contit").inner_text().strip(),
    }


def prepare_turn(page, prompt, model, turn, files=()):
    if not prompt.strip():
        raise ValueError("问题不能为空。")
    history = page.locator(HISTORY)
    editor = page.get_by_placeholder("请输入对话内容")
    replies = history.locator(".chat-message.assistant")
    if (
        not page.url.startswith(ORIGIN + "/")
        or page.locator(MODEL).inner_text().strip() != model
        or replies.count() != turn
        or history.locator(".chat-message.user").count() != turn
        or editor.input_value()
    ):
        raise RuntimeError("站点、模型或对话内容已变化，未发送本轮问题。")
    for file in files:
        with page.expect_response(
            lambda r: r.url.split("?")[0] == ORIGIN + "/htk/chat/upload/chat/file"
            and r.request.method == "POST"
        ) as upload:
            page.locator('input[type=file][accept*=".txt"]').set_input_files(file)
        if not upload.value.ok or not upload.value.json().get("success"):
            raise RuntimeError("官网未接受附件，未发送问题。")
        page.locator("main .xiawendw").get_by_text(file["name"], exact=True).first.wait_for()
    editor.fill(prompt)
    if editor.input_value() != prompt:
        raise RuntimeError("输入框内容与问题不一致，未发送。")
    return editor


def send_turn(page, prompt, model, turn, files=()):
    prepare_turn(page, prompt, model, turn, files).press("Enter")
    reply = page.locator(HISTORY + " .chat-message.assistant").nth(turn)
    # The guide repeats both sides. Read only the new assistant bubble.
    reply.locator(".msg-actions .anticon-copy").wait_for(state="attached", timeout=180_000)
    answer = reply.locator(".msg-text .markdown-renderer").inner_text().strip()
    if not answer:
        raise RuntimeError("未读到完整回复，请在官网核对本轮记录，勿直接重发。")
    return {"turn": turn + 1, "model": model, "answer": answer}


def stream_reply(page, model, prompt, files=()):
    """Forward the official page's answer deltas, never its reasoning or auth data."""
    page.goto(ORIGIN + "/dialogue", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入对话内容").wait_for()
    models(page, model)
    editor = prepare_turn(page, prompt, model, 0, files)
    page.evaluate(Path(__file__).with_name("answer_stream.js").read_text(encoding="utf-8"))
    editor.press("Enter")
    pending = ""
    while True:
        piece = page.evaluate("() => window.skdReadAnswer()")
        if piece is None:
            raise RuntimeError("官网在结束事件前断开，请检查会话。")
        pending += piece
        while "\n" in pending:
            line, pending = pending.split("\n", 1)
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            event = json.loads(data)
            if event.get("error"):
                raise RuntimeError("上游模型返回错误。")
            for choice in event.get("choices", []):
                content = choice.get("delta", {}).get("content")
                if content:
                    yield content
                if choice.get("finish_reason") == "stop":
                    return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=["chrome", "msedge", "chromium"], default="chrome")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("models", help="查看可用模型和所选模型说明，不发消息")
    listing.add_argument("--model")
    chat = commands.add_parser("chat", help="按顺序在同一新会话中提问")
    chat.add_argument("--model", required=True)
    chat.add_argument("--send", required=True, action="store_true", help="确认发送，可能消耗校内额度")
    chat.add_argument("--file", action="append", type=Path, help="上传到首轮消息的文档，可重复")
    source = chat.add_mutually_exclusive_group(required=True)
    source.add_argument("--prompt", action="append", help="可重复；用 - 从标准输入读取一条完整问题")
    source.add_argument("--interactive", action="store_true", help="逐行提问，空行或 EOF 结束")
    args = parser.parse_args()
    files = []
    if args.command == "chat" and args.file:
        from dialogue import attachment
        files = [attachment(path.name, path.read_bytes()) for path in args.file]
    if args.command == "chat" and args.prompt:
        if args.prompt.count("-") > 1:
            parser.error("标准输入只能读取一次")
        prompts = [sys.stdin.read() if s == "-" else s for s in args.prompt]
        if not all(s.strip() for s in prompts):
            parser.error("问题不能为空")

    import requests
    try:
        from playwright.sync_api import Error, sync_playwright
    except ModuleNotFoundError as exc:
        parser.exit(1, f"{exc}；请安装 GenAI 依赖：python -m pip install playwright\n")
    from skd_login.accounts import AccountError

    try:
        with sync_playwright() as pw:
            channel = None if args.channel == "chromium" else args.channel
            with closing(pw.chromium.launch(channel=channel)) as browser:
                page = browser.new_page(locale="zh-CN")
                open_dialogue(page)
                info = models(page, args.model)
                if args.command == "models":
                    print(json.dumps(info, ensure_ascii=False))
                    return
                if args.interactive:
                    print(info["notice"], file=sys.stderr, flush=True)
                    prompts = iter(lambda: sys.stdin.readline().strip(), "")
                for i, question in enumerate(prompts):
                    result = send_turn(page, question, args.model, i, files if i == 0 else ())
                    print(json.dumps(result, ensure_ascii=False), flush=True)
    except (Error, requests.RequestException) as exc:
        # Browser/network exceptions may include the private SSO return URL.
        parser.exit(1, f"GenAI {type(exc).__name__}：请检查浏览器、认证状态及官网会话，未自动重发。\n")
    except (AccountError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
