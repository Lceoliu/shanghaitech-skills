"""Tests for credential loading and session persistence."""

from __future__ import annotations

import json

import pytest
from requests.cookies import create_cookie

from skd_login import SKDLoginClient, load_credentials_from_env
from skd_login._persistence import load_credentials


def test_save_and_load_roundtrip(tmp_path) -> None:
    session_path = tmp_path / "session.json"

    writer = SKDLoginClient(
        username="alice",
        password="secret",
        session_state_path=session_path,
    )
    writer.session.cookies.set_cookie(
        create_cookie(
            name="SESSION",
            value="abc123",
            domain="ids.shanghaitech.edu.cn",
            path="/",
        )
    )
    writer.is_logged_in = True
    writer.save_session_state(include_credentials=True)

    payload = json.loads(session_path.read_text(encoding="utf-8"))
    assert payload["cookies"][0]["name"] == "SESSION"
    assert payload["cookies"][0]["value"] == "abc123"
    assert payload["username"] == "alice"
    assert payload["password"] == "secret"

    reader = SKDLoginClient(session_state_path=session_path)
    reader.validate_session = lambda: True  # type: ignore[method-assign]
    assert reader.load_session_state() is True
    assert reader.username == "alice"
    assert reader.password == "secret"
    assert reader.session.cookies.get("SESSION") == "abc123"


def test_load_credentials_ini(tmp_path) -> None:
    cred = tmp_path / "cred.ini"
    cred.write_text(
        "[user_info]\nusername = bob\npassword = s3cret\n",
        encoding="utf-8",
    )
    client = SKDLoginClient(credential_path=cred)
    u, p = client.load_credentials_from_file()
    assert (u, p) == ("bob", "s3cret")


def test_load_credentials_json(tmp_path) -> None:
    cred = tmp_path / "cred.json"
    cred.write_text(
        json.dumps({"username": "carol", "password": "pw123"}),
        encoding="utf-8",
    )
    client = SKDLoginClient(credential_path=cred)
    u, p = client.load_credentials_from_file()
    assert (u, p) == ("carol", "pw123")


def test_load_credentials_legacy_two_line(tmp_path) -> None:
    cred = tmp_path / "cred.txt"
    cred.write_text('Username = "dave"\nPassword = "p@ss"\n', encoding="utf-8")
    u, p = load_credentials(cred)
    assert (u, p) == ("dave", "p@ss")


def test_load_credentials_plain_two_line(tmp_path) -> None:
    cred = tmp_path / "cred.txt"
    cred.write_text("eve\nhunter2\n", encoding="utf-8")
    u, p = load_credentials(cred)
    assert (u, p) == ("eve", "hunter2")


def test_load_credentials_from_env_success(monkeypatch) -> None:
    monkeypatch.setenv("SKD_USERNAME", "env_user")
    monkeypatch.setenv("SKD_PASSWORD", "env_pass")
    u, p = load_credentials_from_env()
    assert (u, p) == ("env_user", "env_pass")


def test_load_credentials_from_env_missing(monkeypatch) -> None:
    monkeypatch.delenv("SKD_USERNAME", raising=False)
    monkeypatch.delenv("SKD_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="SKD_USERNAME"):
        load_credentials_from_env()


def test_ensure_credentials_fallback_to_env(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SKD_ACCOUNTS_DIR", str(tmp_path / "empty_accounts"))
    monkeypatch.delenv("SKD_IDS_PROFILE", raising=False)
    monkeypatch.setenv("SKD_USERNAME", "env_user")
    monkeypatch.setenv("SKD_PASSWORD", "env_pass")
    client = SKDLoginClient()  # no username/password/credential_path
    client._ensure_credentials()
    assert client.username == "env_user"
    assert client.password == "env_pass"


def test_ensure_credentials_raises_when_nothing(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SKD_ACCOUNTS_DIR", str(tmp_path / "empty_accounts"))
    monkeypatch.delenv("SKD_IDS_PROFILE", raising=False)
    monkeypatch.delenv("SKD_USERNAME", raising=False)
    monkeypatch.delenv("SKD_PASSWORD", raising=False)
    client = SKDLoginClient()
    with pytest.raises(ValueError, match="No credentials available"):
        client._ensure_credentials()
