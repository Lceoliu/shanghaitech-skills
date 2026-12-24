"""No personal mailbox, accounts, network or timers needed for the inbox tests."""

import importlib.util
import json
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from skd_login_components import center, center_sources as readers, faculty, knowledge
from skd_login_components.center import Entry

HOME = Path(__file__).resolve().parents[1] / "agent/skills"
SPEC = importlib.util.spec_from_file_location("campus_center_cli", HOME / "skd-campus-center/scripts/center.py")
CLI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CLI)


@pytest.fixture
def db(tmp_path):
    with closing(center.connect(tmp_path / "db.sqlite")) as connection:
        yield connection


def test_source_baselines_updates_and_delivery_across_restart(tmp_path, monkeypatch, capsys):
    path = tmp_path / "db.sqlite"
    prefix = ["--db", str(path)]
    data = {name: [Entry("1", "announcement", name)] for name in readers.READERS}
    monkeypatch.setattr(readers, "configured", lambda *_: True)
    for source in data:
        monkeypatch.setitem(readers.READERS, source, lambda a, prev, s=source: data[s])
    assert CLI.main([*prefix, "sync"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert len(first["reports"]) == 5 and first["pending"] == 0
    data["ecourse"][0] = Entry("1", "announcement", "新通知", "private text")
    data["mail"].append(Entry("2", "email", "报名表", "private body", sender="teacher@example.test"))

    def bad_feed(*_):
        yield Entry("partial", "discussion", "not committed")
        raise RuntimeError("sensitive data")

    monkeypatch.setitem(readers.READERS, "piazza", bad_feed)
    assert CLI.main([*prefix, "sync"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["pending"] == 2 and "sensitive data" not in str(report)
    assert CLI.main([*prefix, "sync", "--source", "mail", "ecourse"]) == 0
    assert json.loads(capsys.readouterr().out)["pending"] == 2
    assert CLI.main([*prefix, "mail", "private", "--sender", "teacher", "--unread"]) == 0
    rid = json.loads(capsys.readouterr().out)["items"][0]["id"]
    assert CLI.main([*prefix, "read", str(rid)]) == 0
    assert json.loads(capsys.readouterr().out)["body"] == "private body"
    assert CLI.main([*prefix, "ack", str(rid)]) == 0
    capsys.readouterr()
    assert CLI.main([*prefix, "changes", "--after", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["cursor"] == 2
    out = tmp_path / "events.jsonl"
    for _ in range(2):
        assert CLI.main([*prefix, "push", "--output", str(out)]) == 0
    lines = out.read_text(encoding="utf8").splitlines()
    assert len(lines) == 2 and "private" not in str(lines)
    assert {json.loads(line)["action"] for line in lines} == {"new", "updated"}
    with closing(center.connect(path)) as db:
        assert not center.search(db, "partial")
        assert len(center.search(db, unread=True)) == 1


def test_hook_failure_retains_events_and_no_body(db, monkeypatch):
    center.ingest(db, "mail", "", [])
    center.ingest(db, "mail", "", [Entry("a", "email", "A", "sensitive")])
    monkeypatch.setenv("SKD_CENTER_WEBHOOK", "https://test.invalid")
    post = MagicMock(side_effect=[NS(status_code=503), NS(status_code=204)])
    monkeypatch.setattr(center.requests, "post", post)
    with pytest.raises(RuntimeError, match="503"):
        center.deliver(db, webhook=True)
    assert center.deliver(db, webhook=True) == 1
    assert center.deliver(db, webhook=True) == 0
    assert post.call_args_list[0] == post.call_args_list[1] and "sensitive" not in str(post.call_args)


def test_archive_search_replace_delete_and_replay(db, tmp_path):
    folder = tmp_path / "course"
    folder.mkdir()
    note = folder / "lecture.md"
    note.write_text("控制理论与稳定性" + "x" * 1650, encoding="utf-8")
    (folder / "replay.json").write_text(json.dumps({"transcript": {"text": "定理证明"}}), encoding="utf-8")
    assert knowledge.index(db, folder, "EE")["new"] == 3
    assert knowledge.index(db, folder, "EE")["updated"] == 0
    assert center.search(db, "定理", course="ee")[0]["preview"] == "定理证明"
    assert center.search(db, "稳定性")[0]["details"]["page"] == 1
    note.write_text("new result", encoding="utf-8")
    assert knowledge.index(db, folder, "EE")["removed"] == 1
    assert not center.search(db, "控制理论")
    assert center.search(db, "new result") and not center.events(db)
    assert not center.search(db, inbox=True)


def test_watched_course_folder_notifies_once_per_file(db, tmp_path):
    library = tmp_path / "course"
    library.mkdir()
    knowledge.index(db, library, "CS", notify=True)
    slides = library / "lecture.md"
    slides.write_text("lecture material " * 900, encoding="utf-8")
    assert knowledge.index(db, library, "CS", notify=True)["notified"] == 1
    assert knowledge.index(db, library, "CS", notify=True)["notified"] == 0
    slides.write_text("changed " * 2700, encoding="utf-8")
    assert knowledge.index(db, library, "CS", notify=True)["notified"] == 1
    assert [(e["title"], e["action"]) for e in center.events(db)] == [
        ("lecture.md", "new"), ("lecture.md", "updated")]


def test_five_readers_use_campus_clients(monkeypatch):
    args = NS(profile="default", course="", semester=None, materials=True, home=HOME, limit=5, account=None)
    monkeypatch.setattr(readers, "get_account", lambda *a: NS(username="u", password="fixture"))
    monkeypatch.setattr(readers.edge_mail, "configured", lambda: True)
    edge = MagicMock(account_id="dept")
    edge.request.return_value = {"items": [{"id": 4, "subject": "期末考试"}], "next_cursor": None}
    edge.message.return_value = {"body_text": "上午"}
    monkeypatch.setattr(readers.edge_mail, "EdgeMail", lambda *a, **kw: edge)
    mail = list(readers.mail(args, set()))[0]
    assert mail.body == "上午" and mail.details["uid"] == 4
    assert not list(readers.mail(args, {mail.key}))
    edge.message.assert_called_once()

    monkeypatch.setattr(readers, "SKDLoginClient", MagicMock())
    bb = MagicMock()
    bb.fetch_deadlines.return_value = [NS(raw={"itemSourceId": 42}, title="Essay", due=10,
                                         course="CS", url="https://example.test", status="open")]
    bb.list_courses.return_value = [NS(id="c", name="CS", url="course")]
    bb.list_course_homepage_sections.return_value = [("公告", readers.BLACKBOARD_BASE_URL + "/announcement")]
    bb.resolve.return_value.text = '<ul id="announcementList"><li id="a"><h3>调课</h3>周五</li></ul>'
    monkeypatch.setattr(readers, "BlackboardClient", lambda _: bb)
    rows = list(readers.blackboard(args, set()))
    assert rows[0].key == "ddl:42" and rows[1].title == "调课"

    ec = MagicMock()
    ec.courses.return_value = [{"id": 1, "name": "计算机"}]
    ec.scan.return_value = {"items": []}
    ec.bulletins.return_value = [{"id": 23, "title": "公告", "content": "<p>时间</p>"}]
    ec.activities.return_value = [{"id": 33, "title": "课件", "description": "abc"}]
    monkeypatch.setattr(readers, "EcourseClient", lambda _: ec)
    assert [r.body for r in readers.ecourse(args, set())] == ["时间", "abc"]

    gs = MagicMock()
    gs.list_courses.return_value = [NS(course_id=3, short_name="CS", full_name="Course")]
    gs.list_assignments.return_value = [NS(title="HW", status="open", due_dates=(1, 2), late_status=None,
                                          get_url=lambda: "assignment")]
    monkeypatch.setattr(readers, "GradescopeClient", lambda **kw: gs)
    assert list(readers.gradescope(args, set()))[0].details["due"] == [1, 2]

    api = readers.runpy.run_path(str(HOME / "skd-piazza-content/scripts/export_piazza_content.py"))
    client = MagicMock()
    client.list_courses.return_value = [NS(id="c", course_number="CS", name="Computer")]
    client.feed.return_value = {"feed": [{"id": 8}]}
    client.get_post.return_value = {"id": 8, "nr": 12, "subject": "说明", "content": "新内容"}
    api["PiazzaClient"] = lambda **kw: client
    monkeypatch.setattr(readers.runpy, "run_path", lambda _: api)
    post = list(readers.piazza(args, set()))[0]
    assert "新内容" in post.body and post.url.endswith("/post/12")


def test_imap_epoch_and_peek_only_new_uids(monkeypatch):
    args = NS(profile="default", home=HOME, limit=10)
    monkeypatch.setattr(readers.edge_mail, "configured", lambda: False)
    monkeypatch.setattr(readers, "get_account", lambda *a: NS(
        username="u", password="fixture", base_url="imaps://imap.shanghaitech.edu.cn:993"))
    stream = MagicMock()
    stream.return_value.__enter__.return_value = conn = MagicMock()
    conn.select.return_value = ("OK", [b"2"])
    conn.response.return_value = ("UIDVALIDITY", [b"123"])
    conn.uid.side_effect = [("OK", [b"41 43"]), ("OK", [(b"2 (UID 43 BODY[] {26}", b"Subject: Topic\r\n\r\nmessage")])]
    monkeypatch.setattr(readers.imaplib, "IMAP4_SSL", stream)
    rows = list(readers.mail(args, {"imap:u:123:41", "imap:u:122:99"}))
    assert [(r.key, r.body) for r in rows] == [("imap:u:123:43", "message")]
    conn.select.assert_called_once_with("INBOX", readonly=True)
    assert conn.uid.call_args_list[0].args[-1] == "42:*"
    assert "BODY.PEEK" in conn.uid.call_args_list[1].args[-1]


def test_changes_keep_original_title_and_source_order(db):
    center.ingest(db, "mail", "me", [Entry("1", "email", "newest"), Entry("2", "email", "oldest")])
    assert center.search(db, source="mail", limit=1)[0]["title"] == "newest"
    center.ingest(db, "ecourse", "me", [])
    for title in ("first title", "changed title"):
        center.ingest(db, "ecourse", "me", [Entry("8", "announcement", title)])
    assert [e["title"] for e in center.events(db)] == ["first title", "changed title"]


def test_directory_rejects_footer_and_preserves_homonyms():
    page = MagicMock()
    page.content = ('<li class="news"><div class="news_title"><a href="https://other.test/">招生</a></div></li>'
                    + ''.join(f'<li class="news"><div class="news_title"><a href="/{i}/page.htm">同名</a>'
                              '</div></li>' for i in (1, 2))).encode()
    session = MagicMock()
    session.get.return_value = page
    names = list(faculty._html(session, "sca", "https://sca.shanghaitech.edu.cn"))
    assert [r[0] for r in names] == ["同名", "同名"]
