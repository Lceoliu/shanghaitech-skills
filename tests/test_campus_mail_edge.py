import base64
import importlib.util
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "agent/skills/skd-campus-mail/scripts/campus_mail.py"
SPEC = importlib.util.spec_from_file_location("mail_skill", SCRIPT)
MAIL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MAIL)


class Response:
    def __init__(self, data, status=200):
        self.value, self.status_code = data, status
        self.content = data if isinstance(data, bytes) else b""

    def json(self):
        return self.value


class FakeEdge:
    def __init__(self):
        self.headers = {}
        self.requests = []
        self.drafts = {}
        self.inbox = {
            "id": 42, "account_id": "owned", "subject": "例会", "sender": "sender@example.test",
            "received_at": "2026-11-20T00:00:00Z", "body_text": "原始邮件",
            "headers": {"To": "Student@ShanghaiTech.edu.cn, colleague@example.test",
                        "Cc": "COLLEAGUE@example.test, cc@example.test", "Reply-To": "reply@example.test",
                        "Bcc": "private@example.test"},
            "attachments": [{"index": 2, "filename": "a.txt", "content_type": "text/plain"}],
            "folder": "INBOX", "flags": [], "tags": [], "attachment_count": 1,
        }

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def request(self, method, url, *, timeout, allow_redirects, params=None, json=None):
        parts = urlsplit(url)
        assert (parts.scheme, parts.hostname, allow_redirects) == ("https", "helper.example.test", False)
        assert self.headers["Authorization"] == "Bearer fixture-only"
        route = parts.path.removeprefix("/api/v1/")
        self.requests.append((method, route, json, params))
        if route == "accounts":
            return Response([{"id": "owned", "email": "student@shanghaitech.edu.cn"},
                             {"id": "other", "email": "other@example.test"}])
        if route == "accounts/owned/folders":
            return Response({"connected": True, "folders": ["INBOX"]})
        if route == "messages":
            return Response({"items": [self.inbox], "next_cursor": 42})
        if route == "messages/42":
            return Response(self.inbox)
        if route == "messages/43":
            return Response(dict(self.inbox, id=43, account_id="other"))
        if route == "messages/42/attachments/2":
            return Response(b"attachment")
        if route == "messages/42/actions":
            return Response({"id": 42, "folder": json.get("folder"), "flags": ["Seen"]})
        if route == "drafts":
            if method == "GET":
                return Response([{"id": key, "account_id": self.drafts[key]["account_id"]} for key in self.drafts])
            key = f"draft-{len(self.drafts) + 1}"
            self.drafts[key] = json
            return Response({"id": key, "account_id": "owned", "status": "draft", "content": json}, 201)
        if route.startswith("drafts/"):
            key = route.split("/")[1]
            if method == "PUT":
                self.drafts[key] = json
            if method == "DELETE":
                del self.drafts[key]
                return Response({"deleted": True})
            return Response({"id": key, "account_id": "owned", "status": "sent" if route.endswith("/send") else "draft",
                             "content": self.drafts[key]})
        raise AssertionError(route)


@pytest.fixture
def backend(tmp_path, monkeypatch):
    edge = FakeEdge()
    config = tmp_path / "client.json"
    config.write_text(json.dumps({"url": "https://helper.example.test", "token": "fixture-only"}))
    monkeypatch.setenv("SKD_MAIL_EDGE_BINDING", str(tmp_path / "binding.txt"))
    for variable in ("EMAIL_HELPER_CLIENT_CONFIG", "EMAIL_HELPER_URL", "EMAIL_HELPER_TOKEN"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(MAIL.requests, "Session", lambda: edge)
    return edge, config


def test_binding_search_pagination_recipients_and_download(backend, capsys, tmp_path):
    edge, config = backend
    assert MAIL.main(["bind-edge", str(config)]) == 0
    capsys.readouterr()
    path = MAIL.edge_mail.binding_path()
    assert path.read_text().strip() == str(config) and "fixture-only" not in path.read_text()
    assert MAIL.main(["search", "例会", "--folder", "INBOX", "--before-id", "100", "--unread"]) == 0
    assert edge.requests[-1][3]["account_id"] == "owned" and edge.requests[-1][3]["before_id"] == 100
    output = json.loads(capsys.readouterr().out)
    assert output["next_cursor"] == 42 and "原始邮件" not in json.dumps(output, ensure_ascii=False)
    assert MAIL.main(["read", "42", "--part", "recipients"]) == 0
    assert "private@example.test" not in capsys.readouterr().out
    target = tmp_path / "result.txt"
    assert MAIL.main(["download", "42", "2", str(target)]) == 0
    assert target.read_bytes() == b"attachment"
    assert MAIL.main(["download", "42", "2", str(target)]) == 1


def test_preview_reply_all_and_forward_never_send_until_confirmed(backend, capsys):
    edge, config = backend
    prefix = ["--edge-config", str(config)]
    assert MAIL.main([*prefix, "reply-all", "42", "--body", "回复"]) == 0
    called = edge.drafts["draft-1"]
    assert called["to"] == ["reply@example.test"]
    assert called["cc"] == ["colleague@example.test", "cc@example.test"]
    assert called["reply_to_message_id"] == 42 and "bcc" not in called
    capsys.readouterr()
    assert MAIL.main([*prefix, "forward", "42", "--to", "wanted@example.test", "--with-original-attachments"]) == 0
    preview = capsys.readouterr().out
    draft = edge.drafts["draft-2"]
    assert draft["subject"] == "Fwd: 例会" and "原始邮件" in draft["body_text"]
    assert "private@example.test" not in draft["body_text"]
    assert base64.b64decode(draft["attachments"][0]["data_base64"]) == b"attachment"
    assert "data_base64" not in preview
    assert MAIL.main([*prefix, "edit-draft", "draft-2", "--subject", "Change"]) == 0
    assert MAIL.main([*prefix, "show-draft", "draft-2"]) == 0
    assert MAIL.main([*prefix, "drafts"]) == 0
    assert not any(route.endswith("/send") for _, route, *_ in edge.requests)
    count = len(edge.requests)
    with pytest.raises(SystemExit) as err:
        MAIL.main([*prefix, "send", "draft-2"])
    assert err.value.code == 2 and len(edge.requests) == count
    capsys.readouterr()
    assert MAIL.main([*prefix, "send", "draft-2", "--confirm"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "sent"
    assert MAIL.main([*prefix, "discard-draft", "draft-1", "--confirm"]) == 0


def test_manage_scopes_message_before_write(backend, capsys):
    edge, config = backend
    prefix = ["--edge-config", str(config), "manage"]
    assert MAIL.main([*prefix, "43", "trash", "--confirm"]) == 1
    assert all(method != "POST" for method, *_ in edge.requests)
    assert MAIL.main([*prefix, "42", "move", "--folder", "Archive", "--confirm"]) == 0
    assert edge.requests[-1][:3] == ("POST", "messages/42/actions", {"action": "move", "folder": "Archive"})
