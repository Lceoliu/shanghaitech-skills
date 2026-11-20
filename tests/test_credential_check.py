"""Unit tests for credential validation (check / batch)."""

from __future__ import annotations

import pytest

from skd_login import (
    CredentialCheckResult,
    check_credentials,
    validate_credentials,
    validate_credentials_batch,
)


def test_check_credentials_empty_inputs() -> None:
    r = check_credentials("", "x")
    assert r.status == "invalid"
    assert "empty" in (r.detail or "")
    r = check_credentials("u", "")
    assert r.status == "invalid"


def test_check_credentials_network_error(monkeypatch) -> None:
    import requests
    import skd_login.client as cm

    class FailingSession:
        def __init__(self):
            self.headers = {}

        def headers_update(self, *a, **k):  # not called
            pass

        def get(self, *a, **k):
            raise requests.RequestException("boom")

        def post(self, *a, **k):
            raise requests.RequestException("boom")

        def close(self):
            pass

        # Required by Session interface
        @property
        def headers(self):
            return self._h

        @headers.setter
        def headers(self, v):
            self._h = v

    def fake_session():
        s = FailingSession()
        s.headers = {}
        return s

    monkeypatch.setattr(cm.requests, "Session", fake_session)
    r = check_credentials("u", "p")
    assert r.status == "network_error"


def test_check_credentials_invalid_password(monkeypatch) -> None:
    import skd_login.client as cm

    class Resp:
        def __init__(self, status=200, text="", json_data=None):
            self.status_code = status
            self.text = text
            self._j = json_data or {}

        def json(self):
            return self._j

    class Session:
        def __init__(self):
            self.headers = {}

        def get(self, url, **kw):
            if "checkNeedCaptcha" in url:
                return Resp(json_data={"isNeed": False})
            # CAS login page with valid tokens
            html = (
                '<html><body>'
                '<input id="pwdEncryptSalt" value="abcd1234abcd1234"/>'
                '<input id="execution" value="exec-token"/>'
                '</body></html>'
            )
            return Resp(text=html)

        def post(self, url, **kw):
            return Resp(text="<html>您提供的用户名或者密码有误</html>")

        def close(self):
            pass

    monkeypatch.setattr(cm.requests, "Session", Session)
    r = check_credentials("u", "wrong")
    assert r.status == "invalid"
    assert "wrong" in (r.detail or "").lower()


def test_check_credentials_captcha_required(monkeypatch) -> None:
    import skd_login.client as cm

    class Resp:
        def __init__(self, text="", json_data=None):
            self.status_code = 200
            self.text = text
            self._j = json_data or {}

        def json(self):
            return self._j

    class Session:
        def __init__(self):
            self.headers = {}

        def get(self, url, **kw):
            if "checkNeedCaptcha" in url:
                return Resp(json_data={"isNeed": True})
            html = (
                '<input id="pwdEncryptSalt" value="abcd1234abcd1234"/>'
                '<input id="execution" value="x"/>'
            )
            return Resp(text=html)

        def post(self, url, **kw):
            return Resp(text="")

        def close(self):
            pass

    monkeypatch.setattr(cm.requests, "Session", Session)
    r = check_credentials("u", "p")
    assert r.status == "captcha_required"


def test_validate_credentials_returns_bool(monkeypatch) -> None:
    import skd_login.client as cm
    monkeypatch.setattr(
        cm, "check_credentials",
        lambda u, p, **kw: CredentialCheckResult(u, "valid"),
    )
    assert validate_credentials("u", "p") is True

    monkeypatch.setattr(
        cm, "check_credentials",
        lambda u, p, **kw: CredentialCheckResult(u, "invalid", "x"),
    )
    assert validate_credentials("u", "p") is False


def test_validate_credentials_batch_sequential(monkeypatch) -> None:
    import skd_login.client as cm

    seen_pairs: list[tuple[str, str]] = []
    sleeps: list[float] = []

    def fake_check(u, p, **kw):
        seen_pairs.append((u, p))
        return CredentialCheckResult(u, "valid" if p == "good" else "invalid")

    monkeypatch.setattr(cm, "check_credentials", fake_check)
    monkeypatch.setattr(cm.time, "sleep", lambda s: sleeps.append(s))

    results = validate_credentials_batch(
        [("a", "good"), ("b", "bad"), ("c", "good")],
        delay_seconds=2.5,
    )
    assert [r.username for r in results] == ["a", "b", "c"]
    assert [r.status for r in results] == ["valid", "invalid", "valid"]
    assert seen_pairs == [("a", "good"), ("b", "bad"), ("c", "good")]
    # No sleep before first; one sleep before each subsequent check
    assert sleeps == [2.5, 2.5]


def test_validate_credentials_batch_callback(monkeypatch) -> None:
    import skd_login.client as cm
    monkeypatch.setattr(
        cm, "check_credentials",
        lambda u, p, **kw: CredentialCheckResult(u, "valid"),
    )
    monkeypatch.setattr(cm.time, "sleep", lambda s: None)

    seen: list[CredentialCheckResult] = []
    validate_credentials_batch(
        [("a", "x"), ("b", "y")],
        delay_seconds=0,
        on_result=seen.append,
    )
    assert [r.username for r in seen] == ["a", "b"]


def test_validate_credentials_batch_stop_on_captcha(monkeypatch) -> None:
    import skd_login.client as cm

    statuses = iter(["valid", "captcha_required", "valid"])
    monkeypatch.setattr(
        cm, "check_credentials",
        lambda u, p, **kw: CredentialCheckResult(u, next(statuses)),
    )
    monkeypatch.setattr(cm.time, "sleep", lambda s: None)

    results = validate_credentials_batch(
        [("a", "x"), ("b", "y"), ("c", "z")],
        delay_seconds=0,
        stop_on_captcha=True,
    )
    # Stops after captcha_required (second pair)
    assert [r.username for r in results] == ["a", "b"]
    assert results[-1].status == "captcha_required"


def test_validate_credentials_batch_continue_on_captcha(monkeypatch) -> None:
    import skd_login.client as cm

    statuses = iter(["captcha_required", "valid", "valid"])
    monkeypatch.setattr(
        cm, "check_credentials",
        lambda u, p, **kw: CredentialCheckResult(u, next(statuses)),
    )
    monkeypatch.setattr(cm.time, "sleep", lambda s: None)

    results = validate_credentials_batch(
        [("a", "x"), ("b", "y"), ("c", "z")],
        delay_seconds=0,
        stop_on_captcha=False,
    )
    assert [r.username for r in results] == ["a", "b", "c"]
