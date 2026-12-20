"""Offline tests for Coremail IMAP client-specific password provisioning."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from skd_login import accounts, coremail_provision


SCRIPT = Path(__file__).resolve().parents[1] / "agent/skills/skd-campus-mail/scripts/campus_mail.py"
SPEC = importlib.util.spec_from_file_location("mail_provision_cli", SCRIPT)
MAIL = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MAIL)


class _MemoryStore:
    def __init__(self):
        self.secrets = {}

    def get_password(self, service, username):
        return self.secrets.get((service, username))

    def set_password(self, service, username, password):
        self.secrets[(service, username)] = password

    def delete_password(self, service, username):
        del self.secrets[(service, username)]


@pytest.fixture
def store(monkeypatch, tmp_path):
    backend = _MemoryStore()
    monkeypatch.setenv("SKD_ACCOUNTS_DIR", str(tmp_path / "accounts"))
    monkeypatch.setattr(accounts, "_backend", lambda: backend)
    return backend


def test_extract_client_password_from_text():
    sample = "已生成客户端专用密码\n专用密码：Ab3$Cd7*Ef9!Gh2@\n请及时复制保存"
    assert coremail_provision.extract_client_password_from_text(sample) == "Ab3$Cd7*Ef9!Gh2@"
    assert coremail_provision.extract_client_password_from_text("没有符合条件的数字 1234567890123456") is None


def test_save_provisioned_imap_credentials_backs_up_web_password(store):
    result = coremail_provision.save_provisioned_imap_credentials(
        username="student@shanghaitech.edu.cn",
        web_password="web-password-fake",
        imap_password="Imap16Char!Pass9",
    )
    assert result["web_password_backed_up"] is True
    assert result["imap_profile"] == "default"
    assert "web-password-fake" not in json.dumps(result)
    assert "Imap16Char!Pass9" not in json.dumps(result)
    assert accounts.get_account("campus-mail-web", "default").password == "web-password-fake"
    assert accounts.get_account("campus-mail", "default").password == "Imap16Char!Pass9"


def test_verify_imap_login(monkeypatch):
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.select.return_value = ("OK", [b"1"])
    monkeypatch.setattr(coremail_provision.imaplib, "IMAP4_SSL", lambda *a, **kw: conn)
    assert coremail_provision.verify_imap_login("u@shanghaitech.edu.cn", "p") is True
    conn.login.assert_called_once_with("u@shanghaitech.edu.cn", "p")
    conn.select.assert_called_once_with("INBOX", readonly=True)


def test_campus_mail_cli_setup_imap_wiring(monkeypatch, capsys):
    fake_result = {
        "status": "ok",
        "username": "student@shanghaitech.edu.cn",
        "imap_profile": "default",
        "web_profile": "default",
        "web_password_backed_up": True,
        "imap_verified": True,
    }
    monkeypatch.setattr(MAIL, "provision_coremail_imap_password", lambda **kw: fake_result)
    rc = MAIL.main(["setup-imap", "--label", "TestClient", "--timeout", "90"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["imap_verified"] is True
