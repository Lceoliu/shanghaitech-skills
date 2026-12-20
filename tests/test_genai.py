"""Offline: no school login, no existing browser profile and no real prompts."""

import json
import runpy
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "agent/skills/skd-genai/scripts/genai.py"
genai = runpy.run_path(str(SCRIPT))


def test_chat_requires_send_before_login(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["genai.py", "chat", "--model", "A", "--prompt", "hello"])
    with pytest.raises(SystemExit) as error:
        genai["main"]()
    assert error.value.code == 2


def test_sso_rejects_other_origin_without_showing_return_url(monkeypatch):
    from types import SimpleNamespace
    from skd_login import core

    response = SimpleNamespace(status_code=200, url="https://other.invalid/?token=fixture")
    client = SimpleNamespace(restore_or_login=lambda: True, close=lambda: None,
                             session=SimpleNamespace(get=lambda *a, **k: response))
    monkeypatch.setattr(core, "SKDLoginClient", lambda **kwargs: client)
    page = Mock()
    with pytest.raises(RuntimeError, match="统一认证未完成") as error:
        genai["open_dialogue"](page)
    page.goto.assert_called_once_with(genai["ORIGIN"] + "/dialogue", wait_until="domcontentloaded")
    assert "fixture" not in str(error.value)


CHAT = """<!doctype html><meta charset="utf-8">
<main>
  <div class="contit">
    <div role="combobox" onclick="menu.hidden=false">
      <span class="ant-select-selection-selected-value" id="label">A</span>
    </div>
  </div>
  <div id="menu" hidden><div role="option">A</div>
    <div role="option" onclick="label.textContent='B';menu.hidden=true"> B </div>
  </div>
  <div class="chat-history" id="log"></div>
  <textarea placeholder="请输入对话内容，回车发送"></textarea>
</main>
<script>
document.querySelector('textarea').onkeydown = function(event) {
  if (event.key !== 'Enter') return;
  event.preventDefault();
  const log = document.querySelector('#log');
  log.insertAdjacentHTML('beforeend',
    '<div class="chat-message user"></div><div class="chat-message assistant">' +
    '<div class="msg-text"><div class="markdown-renderer">partial</div></div></div>' +
    '<div class="question-guide">not an answer</div>');
  const turn = log.querySelectorAll('.user').length;
  log.querySelectorAll('.user')[turn-1].textContent = this.value;
  this.value = '';
  const reply = log.querySelectorAll('.assistant')[turn-1];
  setTimeout(() => {
    reply.querySelector('.markdown-renderer').textContent = turn === 1 ? '391' : '400';
    reply.insertAdjacentHTML('beforeend','<div class="msg-actions"><i class="anticon-copy"></i></div>');
  }, 60);
};
</script>"""


def test_model_selection_and_sequential_chat_offline(monkeypatch, capsys):
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as engine:
        if Path(engine.chromium.executable_path).exists():
            channel = "chromium"
        elif Path("C:/Program Files/Google/Chrome/Application/chrome.exe").is_file():
            channel = "chrome"
        else:
            pytest.skip("Requires Chromium or Chrome for the isolated UI fixture")

    def open_fixture(page):
        page.route("**/*", lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=CHAT))
        page.goto(genai["ORIGIN"] + "/")
        with pytest.raises(RuntimeError, match="模型不可用"):
            genai["models"](page, "missing")
        assert page.locator(".chat-message").count() == 0

    original = genai["send_turn"]
    prompts = ["17 × 23 = ?", "再加 9"]

    def verify_input(page, question, model, turn, files):
        result = original(page, question, model, turn, files)
        assert page.locator(".chat-message.user").all_text_contents() == prompts[:turn + 1]
        with pytest.raises(RuntimeError, match="未发送"):
            original(page, question, model, turn)
        return result

    monkeypatch.setitem(genai["main"].__globals__, "open_dialogue", open_fixture)
    monkeypatch.setitem(genai["main"].__globals__, "send_turn", verify_input)
    monkeypatch.setattr(sys, "argv", ["genai.py", "--channel", channel, "chat", "--model", "B",
                                     "--send", "--prompt", prompts[0], "--prompt", prompts[1]])
    genai["main"]()
    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == [
        {"turn": 1, "model": "B", "answer": "391"},
        {"turn": 2, "model": "B", "answer": "400"},
    ]


def test_local_openai_chat_protocol(monkeypatch):
    pytest.importorskip("flask")
    pytest.importorskip("jsonschema")
    pytest.importorskip("playwright.sync_api")
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    api = runpy.run_path(str(SCRIPT.with_name("openai_api.py")))
    generate = Mock(return_value="391")
    client = api["create_app"]("fixture", ["A"], generate).test_client()
    path = "/v1/chat/completions"
    auth = {"Authorization": "Bearer fixture"}
    data = {"model": "A", "messages": [{"role": "user", "content": "17 × 23"}]}
    assert client.post(path, json=data).status_code == 401
    assert client.get("/v1/models", headers=auth).json["data"][0]["id"] == "A"
    assert client.post(path, headers=auth, json={**data, "model": "B"}).status_code == 404
    assert client.post(path, headers=auth, json={**data, "tools": [{"type": "unsupported"}]}).status_code == 400
    generate.assert_not_called()
    reply = client.post(path, headers=auth, json=data).json
    assert reply["choices"][0]["message"]["content"] == "391"
    generate.assert_called_once_with("A", "17 × 23")
    data["messages"].extend([reply["choices"][0]["message"], {"role": "user", "content": "+9"}])
    generate.return_value = "400"
    stream = client.post(path, headers=auth, json={**data, "stream": True})
    frames = stream.get_data(as_text=True).strip().split("\n\n")
    assert stream.mimetype == "text/event-stream" and frames[-1] == "data: [DONE]"
    assert json.loads(frames[1].removeprefix("data: "))["choices"][0]["delta"]["content"] == "400"
    assert json.loads(generate.call_args.args[1].split("\n", 1)[1]) == data["messages"]
    generate.side_effect = RuntimeError("private callback URL")
    failed = client.post(path, headers=auth, json=data)
    assert failed.status_code == 502 and "private" not in failed.text
    assert generate.call_count == 3
