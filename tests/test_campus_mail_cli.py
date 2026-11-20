"""Offline protocol and MIME fixtures for the ShanghaiTech campus mail CLI."""

from email import policy
from email.message import EmailMessage
import importlib.util
import json
from pathlib import Path
import ssl
from types import SimpleNamespace

import pytest


@pytest.fixture
def cli():
    script = (
        Path(__file__).parents[1] / "agent" / "skills" / "skd-campus-mail"
        / "scripts" / "campus_mail.py"
    )
    spec = importlib.util.spec_from_file_location("campus_mail", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def wire_message(subject):
    message = EmailMessage(policy=policy.SMTP)
    message["Subject"] = subject
    message["From"] = "Accounts <sender@example.test>"
    message["To"] = "recipient@example.test"
    message["Bcc"] = "private@example.test"
    message["Date"] = "Thu, 19 Nov 2026 09:00:00 +0800"
    return message


def header_block(subject):
    message = wire_message(subject)
    del message["To"]
    del message["Bcc"]
    return message.as_bytes()


def imap_literal(sequence, uid, field, payload, uid_after=False):
    prefix = f"{sequence} (" + ("" if uid_after else f"UID {uid} ")
    return [
        (f"{prefix}{field} {{{len(payload)}}}".encode("ascii"), payload),
        f" UID {uid})".encode("ascii") if uid_after else b")",
    ]


@pytest.fixture
def inbox(cli, monkeypatch):
    class FakeInbox:
        count = 6
        uid_results = {}
        events = []

        def __init__(self, host, port, *, ssl_context, timeout):
            assert (host, port) == ("imap.shanghaitech.edu.cn", 993)
            assert ssl_context.check_hostname
            assert ssl_context.verify_mode == ssl.CERT_REQUIRED

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self, username, password):
            assert (username, password) == ("student@example.test", "fixture-only-password")

        def select(self, mailbox, readonly=False):
            assert (mailbox, readonly) == ("INBOX", True)
            return "OK", [str(self.count).encode("ascii")]

        def fetch(self, sequence, fields):
            self.events.append(("fetch", sequence, fields))
            header_field = "BODY[HEADER.FIELDS (SUBJECT FROM DATE)]"
            return "OK", (
                imap_literal(4, 41, header_field, header_block("Quiz reminder"))
                + imap_literal(5, 43, header_field, header_block("考试 QUIZ 更新"), uid_after=True)
                + imap_literal(6, 45, header_field, header_block("其他通知"))
            )

        def uid(self, command, uid, fields):
            self.events.append((command, uid, fields))
            field = fields.removeprefix("(UID ").removesuffix(")").replace("BODY.PEEK", "BODY")
            if self.uid_results.get(uid) is None:
                return "OK", [None]
            return "OK", imap_literal(5, int(uid), field, self.uid_results[uid])

    def get_account(service, profile):
        assert service == "campus-mail"
        FakeInbox.events.append(("account", profile))
        return SimpleNamespace(
            username="student@example.test",
            password="fixture-only-password",
            base_url="imaps://imap.shanghaitech.edu.cn:993",
        )

    monkeypatch.setattr(cli.imaplib, "IMAP4_SSL", FakeInbox)
    monkeypatch.setattr(cli, "get_account", get_account)
    return FakeInbox


@pytest.mark.parametrize(("query", "expected"), [("考试", [43]), ("quiz", [43, 41]), ("missing", [])])
def test_search_matches_decoded_subjects_in_bounded_window(cli, inbox, capsys, query, expected):
    assert cli.main(["--backend", "imap", "--profile", "work", "search", query, "--limit", "3"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["mailbox"] == "INBOX"
    assert result["scanned"] == result["limit"] == 3
    assert [message["uid"] for message in result["matches"]] == expected
    assert inbox.events == [
        ("account", "work"),
        ("fetch", "4:6", "(UID BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE)])"),
    ]


def test_empty_inbox_does_not_issue_fetch(cli, inbox, capsys):
    inbox.count = 0
    assert cli.main(["--backend", "imap", "search", "考试"]) == 0
    assert json.loads(capsys.readouterr().out)["scanned"] == 0
    assert inbox.events == [("account", "default")]


def test_read_headers_only_fetches_visible_fields_for_uid(cli, inbox, capsys):
    inbox.uid_results["43"] = wire_message("考试通知").as_bytes()
    assert cli.main(["--backend", "imap", "read", "43", "--part", "headers"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "ok" and result["uid"] == 43
    assert result["headers"]["subject"] == "考试通知"
    assert set(result["headers"]) == {"subject", "from", "date"}
    assert inbox.events[-1] == ("FETCH", "43", "(UID BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE)])")


def test_recipients_lists_only_visible_to_and_cc_for_the_requested_uid(cli, inbox, capsys):
    message = wire_message("通知")
    del message["To"]
    message["To"] = "Team: 张同学 <first@example.test>, second@example.test;"
    message["Cc"] = "Copy <copy@example.test>"
    message.set_content("To: forwarded@example.test")
    inbox.uid_results["43"] = message.as_bytes()

    assert cli.main(["--backend", "imap", "read", "43", "--part", "recipients"]) == 0
    output = capsys.readouterr().out
    assert json.loads(output) == {
        "mailbox": "INBOX",
        "uid": 43,
        "status": "ok",
        "to": [
            {"name": "张同学", "address": "first@example.test"},
            {"name": "", "address": "second@example.test"},
        ],
        "cc": [{"name": "Copy", "address": "copy@example.test"}],
    }
    assert inbox.events[-1] == ("FETCH", "43", "(UID BODY.PEEK[HEADER.FIELDS (TO CC)])")


def test_read_body_and_attachment_manifest_do_not_emit_attachment_bytes(cli, inbox, capsys):
    message = wire_message("通知")
    message.set_content("考试时间已更新。")
    message.add_alternative("<p>HTML alternative</p>", subtype="html")
    message.add_attachment(b"private file payload", maintype="application", subtype="pdf", filename="复习.pdf")
    inbox.uid_results["43"] = message.as_bytes()

    assert cli.main(["--backend", "imap", "read", "43", "--part", "body"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["body"].strip() == "考试时间已更新。"
    assert result["truncated"] is False
    assert inbox.events[-1] == ("FETCH", "43", "(UID BODY.PEEK[])")

    assert cli.main(["--backend", "imap", "read", "43", "--part", "attachments"]) == 0
    output = capsys.readouterr().out
    assert json.loads(output)["attachments"] == [
        {"filename": "复习.pdf", "content_type": "application/pdf", "disposition": "attachment"}
    ]
    assert "private file payload" not in output
    assert "recipient@example.test" not in output
    assert "private@example.test" not in output
    assert "考试时间已更新" not in output


def test_html_only_body_is_text_and_a_missing_uid_is_distinct(cli, inbox, capsys):
    message = wire_message("通知")
    message.set_content("<p>考试时间</p><script>ignore me</script><img src='https://example.test/p.png'>", subtype="html")
    inbox.uid_results["43"] = message.as_bytes()
    assert cli.main(["--backend", "imap", "read", "43"]) == 0
    assert json.loads(capsys.readouterr().out)["body"] == "考试时间"

    assert cli.main(["--backend", "imap", "read", "44"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "not_found"


def test_imap_login_failure_does_not_echo_credentials(cli, inbox, monkeypatch, capsys):
    def reject(self, username, password):
        raise cli.imaplib.IMAP4.error(f"Login denied for {username} with {password}")

    monkeypatch.setattr(inbox, "login", reject)
    assert cli.main(["--backend", "imap", "search", "quiz"]) == 1
    output = capsys.readouterr()
    assert "fixture-only-password" not in output.err
    assert "student@example.test" not in output.err
    assert output.out == ""
