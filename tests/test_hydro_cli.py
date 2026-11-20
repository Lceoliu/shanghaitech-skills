"""Exercise the Hydro CLI with offline fixtures derived from the upstream handlers."""

import importlib.util
import json
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from skd_login.accounts import Account


HOMEWORK_ID = "66d970e4223570be062a6ac9"
TRAINING_ID = "66d970e4223570be062a6aca"
OTHER_TRAINING_ID = "66d970e4223570be062a6acb"
LOGIN = {"builtInLogin": True, "loginMethods": [], "redirect": ""}
USER = {"_id": 42, "uname": "example-student"}


@pytest.fixture
def cli():
    script = Path(__file__).parents[1] / "agent/skills/skd-hydro/scripts/hydro.py"
    spec = importlib.util.spec_from_file_location("hydro_cli", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def profiles(cli, monkeypatch):
    accounts = {
        "root": Account("hydro", "root", "student@example.org", base_url="https://oj.example.org", password="mock+password"),
        "domain": Account("hydro", "domain", "another-user", base_url="https://judge.example.net:8443/d/cs101", password="different-mock-password"),
    }

    def get_account(provider, name):
        assert provider == "hydro"
        if name not in accounts:
            raise cli.AccountError("Configure this Hydro profile locally.")
        return accounts[name]

    monkeypatch.setattr(cli, "get_account", get_account)
    return accounts


@pytest.fixture
def upstream(monkeypatch):
    calls = []
    replies = {}

    def send(adapter, request, **kwargs):
        assert request.headers["Accept"] == "application/json"
        calls.append(request)
        status, body, *headers = replies[(request.method, request.url)]
        rsp = requests.Response()
        rsp.request = request
        rsp.url = request.url
        rsp.status_code = status
        rsp._content = (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
        rsp._content_consumed = True
        rsp.encoding = "utf-8"
        message = Message()
        for name, value in (headers[0] if headers else {}).items():
            rsp.headers[name] = value
            message[name] = value
        rsp.raw = SimpleNamespace(_original_response=SimpleNamespace(msg=message))
        return rsp

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return replies, calls


def mock_login(replies, base_url, collection):
    login = f"{base_url}/login"
    replies[("GET", login)] = (200, LOGIN)
    replies[("POST", login)] = (
        200, {"url": f"{urlsplit(base_url).path}/{collection}"},
        {"Set-Cookie": "sid=offline-session; Path=/; Secure; HttpOnly"},
    )


def test_homework_keeps_domain_path_and_distinct_deadlines(cli, profiles, upstream, capsys):
    replies, calls = upstream
    account = profiles["domain"]
    base = account.base_url
    mock_login(replies, base, "homework")
    doc = {
        "_id": HOMEWORK_ID,
        "docId": HOMEWORK_ID,
        "title": "第一周作业",
        "rule": "homework",
        "assign": ["CS101"],
        "beginAt": "2024-09-01T00:00:00.000Z",
        "penaltySince": "2024-09-08T12:00:00.000Z",
        "endAt": "2024-09-10T12:00:00.000Z",
        "pids": [104, 108],
    }
    replies[("GET", f"{base}/homework?page=2")] = (200, {
        "tdocs": [doc],
        "calendar": [{**doc, "endAt": doc["penaltySince"], "url": "https://another.example.org/homework/unsafe"}],
        "UserContext": USER,
        "page": 2,
        "tpcount": 4,
    })

    assert cli.main(["homework", "--profile", "domain", "--page", "2"]) == 0
    output = capsys.readouterr()
    assert json.loads(output.out) == {
        "collection": "homework",
        "page": 2,
        "total_pages": 4,
        "items": [{
            "id": HOMEWORK_ID,
            "title": "第一周作业",
            "groups": ["CS101"],
            "begins_at": doc["beginAt"],
            "due_at": doc["penaltySince"],
            "hard_deadline_at": doc["endAt"],
            "submitted": None,
            "url": f"{base}/homework/{HOMEWORK_ID}",
        }],
    }
    assert not output.err
    assert [(req.method, req.url) for req in calls] == [
        ("GET", f"{base}/login"),
        ("POST", f"{base}/login"),
        ("GET", f"{base}/homework?page=2"),
    ]
    assert parse_qs(calls[1].body) == {
        "uname": [account.username], "password": [account.password], "redirect": ["/d/cs101/homework"],
    }
    assert calls[1].headers["Referer"] == f"{base}/login"
    assert calls[2].headers["X-Hydro-Inject"] == "usercontext"
    assert calls[2].headers["Cookie"] == "sid=offline-session"


def test_training_labeled_with_only_the_current_users_status(cli, profiles, upstream, capsys):
    replies, calls = upstream
    account = profiles["root"]
    base = account.base_url
    mock_login(replies, base, "training")
    docs = [{"docId": TRAINING_ID, "title": "Algorithms"}, {"docId": OTHER_TRAINING_ID, "title": "Graphs"}]
    replies[("GET", f"{base}/training?page=1")] = (200, {
        "tdocs": docs,
        "tdict": {doc["docId"]: doc for doc in docs},
        "tsdict": {TRAINING_ID: {"uid": 42, "docId": TRAINING_ID, "enroll": 1, "done": True}},
        "UserContext": USER,
        "page": 1,
        "tpcount": 1,
    })

    assert cli.main(["--profile", "root", "training"]) == 0
    assert json.loads(capsys.readouterr().out)["items"] == [
        {"id": TRAINING_ID, "title": "Algorithms", "url": f"{base}/training/{TRAINING_ID}", "enrolled": True, "completed": True},
        {"id": OTHER_TRAINING_ID, "title": "Graphs", "url": f"{base}/training/{OTHER_TRAINING_ID}", "enrolled": False, "completed": None},
    ]
    assert parse_qs(calls[1].body)["password"] == [account.password]
    assert len(calls) == 3


@pytest.mark.parametrize(("body", "message"), [
    ("<html>Another OJ</html>", "确认站型"),
    ({"login": True}, "未发送账号凭据"),
    ({"builtInLogin": False, "loginMethods": [{"id": "sso"}]}, "未启用内置登录"),
])
def test_unknown_oj_or_sso_is_stopped_before_sending_password(cli, profiles, upstream, capsys, body, message):
    replies, calls = upstream
    replies[("GET", f"{profiles['root'].base_url}/login")] = (200, body)
    assert cli.main(["homework", "--profile", "root"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert message in output.err
    assert len(calls) == 1 and calls[0].body is None


@pytest.mark.parametrize(("reply", "message"), [
    ((307, "", {"Location": "https://other.example.net/redirect", "Set-Cookie": "sid=blocked; Path=/; Secure"}), "未跟随"),
    ((200, {"url": "https://other.example.net/redirect"}), "未跟随"),
    ((403, {"error": {"message": "Mock echo of mock+password"}}), "HTTP 403"),
    ((429, {"error": {"message": "Rate limit"}}), "HTTP 429"),
])
def test_login_failures_do_not_follow_or_print_secrets(cli, profiles, upstream, capsys, reply, message):
    replies, calls = upstream
    base = profiles["root"].base_url
    mock_login(replies, base, "homework")
    replies[("POST", f"{base}/login")] = reply
    assert cli.main(["homework", "--profile", "root"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert message in output.err and "mock+password" not in output.err
    assert [req.url for req in calls] == [f"{base}/login"] * 2


@pytest.mark.parametrize(("listing", "message"), [
    ({"url": "/login?redirect=%2Fhomework"}, "未建立"),
    ({"UserContext": {"_id": 0}, "tdocs": []}, "未建立"),
    ({"tdocs": []}, "无法确认登录"),
    ({"UserContext": USER, "assignments": [], "page": 1, "tpcount": 1}, "不支持的数据格式"),
])
def test_list_error_is_not_reported_as_no_homework(cli, profiles, upstream, capsys, listing, message):
    replies, _ = upstream
    base = profiles["root"].base_url
    mock_login(replies, base, "homework")
    replies[("GET", f"{base}/homework?page=1")] = (200, listing)
    assert cli.main(["homework", "--profile", "root"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert message in output.err


def test_empty_list_and_missing_profile_are_distinct(cli, profiles, upstream, capsys):
    replies, calls = upstream
    assert cli.main(["homework", "--profile", "missing"]) == 1
    assert "Configure this Hydro profile" in capsys.readouterr().err
    assert not calls
    base = profiles["root"].base_url
    mock_login(replies, base, "homework")
    replies[("GET", f"{base}/homework?page=1")] = (200, {
        "UserContext": USER, "tdocs": [], "calendar": [], "page": 1, "tpcount": 0,
    })
    assert cli.main(["homework", "--profile", "root"]) == 0
    assert json.loads(capsys.readouterr().out)["items"] == []


def test_training_refuses_state_for_another_account(cli, profiles, upstream, capsys):
    replies, _ = upstream
    base = profiles["root"].base_url
    mock_login(replies, base, "training")
    replies[("GET", f"{base}/training?page=1")] = (200, {
        "UserContext": USER, "page": 1, "tpcount": 1,
        "tdocs": [{"docId": TRAINING_ID, "title": "Algorithms"}],
        "tsdict": {TRAINING_ID: {"uid": 84, "enroll": 1, "done": True}},
    })
    assert cli.main(["training", "--profile", "root"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "无法确认为当前账户" in output.err


def test_hydro_reads_all_pages_without_another_login(cli, profiles, upstream, capsys):
    replies, calls = upstream
    base = profiles["root"].base_url
    mock_login(replies, base, "homework")
    for n, doc_id in [(1, HOMEWORK_ID), (2, TRAINING_ID)]:
        replies[("GET", f"{base}/homework?page={n}")] = (200, {
            "tdocs": [{"docId": doc_id, "title": f"page {n}"}],
            "UserContext": USER, "page": n, "tpcount": 2,
        })
    assert cli.main(["homework", "--profile", "root", "--all-pages"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["pages_read"] == len(result["items"]) == 2
    assert sum(req.method == "POST" for req in calls) == 1


def test_submit_code_preflight_uses_normal_route_and_posts_once(cli, profiles, upstream, tmp_path):
    from hashlib import sha256
    replies, calls = upstream
    account = profiles["domain"]
    base = account.base_url
    rid = "ab" * 12
    target = base + "/p/P100/submit"
    mock_login(replies, base, "p/P100/submit")
    packet = {"UserContext": USER, "pdoc": {"pid": "P100", "config": {"type": "default"}},
              "langRange": {"py": "Python"}}
    replies[("GET", target)] = (200, packet)
    replies[("POST", target)] = (200, {"rid": rid, "url": f"/d/cs101/record/{rid}"})
    path = tmp_path / "code.py"
    raw = b"print(123)"
    path.write_bytes(raw)
    marked = []
    proposal = {"url": target, "site": base, "language": "py",
                "files": [{"path": str(path), "bytes": len(raw), "sha256": sha256(raw).hexdigest()}]}
    result = cli.send_source(account, proposal, "none", before_post=lambda: marked.append(True))
    assert result == {"platform": "hydro", "status": "submitted", "reference": rid,
                      "page": base + "/record/" + rid}
    assert marked == [True]
    posts = [r for r in calls if (r.method, r.url) == ("POST", target)]
    assert len(posts) == 1 and parse_qs(posts[0].body) == {"lang": ["py"], "code": ["print(123)"]}
    replies[("GET", target)] = (200, {**packet, "langRange": {"cpp": "C++"}})
    with pytest.raises(cli.HydroError, match="没有发送"):
        cli.send_source(account, proposal, "none", before_post=lambda: marked.append(True))
    assert marked == [True] and len([r for r in calls if (r.method,r.url) == ("POST",target)]) == 1
