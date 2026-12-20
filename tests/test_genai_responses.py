"""Offline protocol tests; generation is always local and synthetic."""

import io
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "agent/skills/skd-genai/scripts"
AUTH = {"Authorization": "Bearer demo"}


@pytest.fixture
def adapter(monkeypatch):
    pytest.importorskip("flask")
    pytest.importorskip("jsonschema")
    pytest.importorskip("playwright.sync_api")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from openai_api import create_app

    generate = Mock()
    return create_app("demo", ["A"], generate).test_client(), generate


@pytest.mark.parametrize("chat", [True, False])
def test_first_delta_does_not_wait_for_answer(adapter, chat):
    client, generate = adapter
    consumed = []

    def chunks():
        yield "首"
        consumed.append("second")
        yield "尾"

    generate.return_value = chunks()
    url = "/v1/chat/completions" if chat else "/v1/responses"
    kwargs = {"messages": [{"role": "user", "content": "go"}]} if chat else {"input": "go"}
    response = client.post(url, headers=AUTH, buffered=False, json={
        "model": "A", "stream": True, **kwargs,
        "tools": [{"type": "function", "name": "test"}],
    })
    iterator = iter(response.response)
    assert "首" in next(frame.decode() for frame in iterator if "首" in frame.decode())
    assert not consumed
    tail = b"".join(iterator).decode()
    assert "尾" in tail and ("[DONE]" if chat else "response.completed") in tail


def test_upload_and_use_only_explicit_attachments(adapter):
    client, generate = adapter
    upload = client.post("/v1/files", headers=AUTH, data={
        "purpose": "user_data", "file": (io.BytesIO(b"sample"), "note.txt"),
    }).json
    assert not generate.called
    fid = upload["id"]
    parts = [{"type": "input_file", "file_id": fid}, {"type": "input_text", "text": "read"}]
    request = {"model": "A", "input": [{"role": "user", "content": parts}], "store": False}
    generate.return_value = iter(["sample"])
    result = client.post("/v1/responses", json=request, headers=AUTH).json
    assert generate.call_args.args[2][0]["buffer"] == b"sample"
    assert client.get("/v1/responses/" + result["id"], headers=AUTH).status_code == 404
    assert client.delete("/v1/files/" + fid, headers=AUTH).json["deleted"]
    assert client.post("/v1/responses", json=request, headers=AUTH).status_code == 400
    assert generate.call_count == 1


def test_mcp_response_continuation(adapter):
    client, generate = adapter
    generate.side_effect = [
        iter(['{"tool_', 'calls":[{"name":"campus.room","arguments":{"course":"X"}}]}']),
        iter(["Lab ", "7"]),
    ]
    tool = {"type": "namespace", "name": "campus", "tools": [
        {"type": "function", "name": "room", "parameters": {
            "type": "object", "properties": {"course": {"type": "string"}}, "required": ["course"],
        }},
    ]}
    result = client.post("/v1/responses", headers=AUTH, json={
        "model": "A", "input": "where?", "tools": [tool], "tool_choice": "required",
    }).json
    call = result["output"][0]
    assert (call["namespace"], call["name"]) == ("campus", "room")
    assert json.loads(call["arguments"]) == {"course": "X"}
    reply = {"type": "function_call_output", "call_id": call["call_id"], "output": "Lab 7"}
    follow = {"model": "A", "input": [reply], "previous_response_id": result["id"]}
    done = client.post("/v1/responses", headers=AUTH, json=follow).json
    assert done["output"][0]["content"][0]["text"] == "Lab 7"
    assert "where?" in generate.call_args.args[1] and "Lab 7" in generate.call_args.args[1]
    assert client.delete("/v1/responses/" + result["id"], headers=AUTH).json["deleted"]
    assert client.post("/v1/responses", headers=AUTH, json=follow).status_code == 404


@pytest.mark.parametrize("bad", [
    {"name": "not_declared", "arguments": {"n": 1}},
    {"name": "calc", "arguments": {"n": "wrong"}},
])
def test_bad_call_never_reaches_agent(adapter, bad):
    client, generate = adapter
    generate.return_value = iter([json.dumps({"tool_calls": [bad]})])
    tool = {"type": "function", "name": "calc", "parameters": {
        "type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}}
    reply = client.post("/v1/responses", headers=AUTH, json={
        "model": "A", "input": "go", "tools": [tool], "stream": True,
    })
    assert "response.failed" in reply.text
    assert "response.completed" not in reply.text and "response.output_item.added" not in reply.text
