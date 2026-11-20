"""Unit tests for the captcha solver hook (no real CAS traffic)."""

from __future__ import annotations

import pytest

from skd_login import (
    CaptchaSolver,
    CredentialCheckResult,
    SKDLoginClient,
    check_credentials,
    default_ddddocr_solver,
    fetch_captcha_image,
    validate_credentials,
)
from skd_login._constants import CAS_CAPTCHA_IMAGE_URL


# ---------------------------------------------------------------------------
# fetch_captcha_image
# ---------------------------------------------------------------------------

def test_fetch_captcha_image_uses_default_url(monkeypatch) -> None:
    seen: dict = {}

    class Resp:
        status_code = 200
        content = b"\xff\xd8\xff" + b"x" * 200  # JPEG-ish

        def raise_for_status(self):
            pass

    class Sess:
        def get(self, url, **kw):
            seen["url"] = url
            seen["params"] = kw.get("params")
            seen["timeout"] = kw.get("timeout")
            return Resp()

    raw = fetch_captcha_image(Sess(), timeout=5.0)
    assert raw.startswith(b"\xff\xd8\xff")
    assert seen["url"] == CAS_CAPTCHA_IMAGE_URL
    assert "ts" in seen["params"]
    assert seen["timeout"] == 5.0


def test_fetch_captcha_image_custom_url(monkeypatch) -> None:
    class Resp:
        status_code = 200
        content = b"abc"

        def raise_for_status(self):
            pass

    captured = {}

    class Sess:
        def get(self, url, **kw):
            captured["url"] = url
            return Resp()

    fetch_captcha_image(Sess(), url="https://example.com/c.png")
    assert captured["url"] == "https://example.com/c.png"


# ---------------------------------------------------------------------------
# default_ddddocr_solver
# ---------------------------------------------------------------------------

def test_default_ddddocr_solver_when_missing(monkeypatch) -> None:
    """Without ddddocr installed, the helper must raise an actionable hint."""
    import sys
    import importlib

    # Hide ddddocr if it's installed in the test env
    monkeypatch.setitem(sys.modules, "ddddocr", None)
    # Forcibly fail the import
    real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__

    def fake_import(name, *a, **kw):
        if name == "ddddocr":
            raise ImportError("simulated missing")
        return real_import(name, *a, **kw)

    monkeypatch.setattr("builtins.__import__", fake_import)
    with pytest.raises(ImportError, match=r"skd-login\[captcha\]"):
        default_ddddocr_solver()


def test_default_ddddocr_solver_lazy_init(monkeypatch) -> None:
    """ddddocr instance should be built lazily, on first call only."""
    constructed: list = []

    class FakeOcr:
        def __init__(self, *, show_ad: bool = False) -> None:
            constructed.append(show_ad)

        def classification(self, b: bytes) -> str:
            return "abcd"

    import sys
    import types

    fake_mod = types.ModuleType("ddddocr")
    fake_mod.DdddOcr = FakeOcr  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "ddddocr", fake_mod)

    solver = default_ddddocr_solver()
    assert constructed == []  # not constructed yet
    assert solver(b"img") == "abcd"
    assert constructed == [False]
    # second call reuses
    assert solver(b"img2") == "abcd"
    assert constructed == [False]


# ---------------------------------------------------------------------------
# Helpers for client tests
# ---------------------------------------------------------------------------

CAS_PAGE_HTML = (
    "<html><body>"
    '<input id="pwdEncryptSalt" value="abcd1234abcd1234"/>'
    '<input id="execution" value="exec-token"/>'
    "</body></html>"
)


class _Resp:
    def __init__(self, *, status=200, text="", json_data=None,
                 content=b"", url=""):
        self.status_code = status
        self.text = text
        self._j = json_data or {}
        self.content = content
        self.url = url
        self.cookies = {}
        self.headers = {}

    def json(self):
        return self._j

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"http {self.status_code}")


# ---------------------------------------------------------------------------
# check_credentials with captcha solver
# ---------------------------------------------------------------------------

def test_check_credentials_no_solver_returns_captcha_required(monkeypatch) -> None:
    import skd_login.client as cm

    class Sess:
        def __init__(self):
            self.headers = {}

        def get(self, url, **kw):
            if "checkNeedCaptcha" in url:
                return _Resp(json_data={"isNeed": True})
            return _Resp(text=CAS_PAGE_HTML)

        def post(self, url, **kw):
            return _Resp()

        def close(self):
            pass

    monkeypatch.setattr(cm.requests, "Session", Sess)
    r = check_credentials("u", "p")
    assert r.status == "captcha_required"


def test_check_credentials_with_solver_succeeds(monkeypatch) -> None:
    """When captcha is required and a solver is given, it should be used and login succeeds."""
    import skd_login.client as cm

    solver_calls: list[bytes] = []

    def fake_solver(image: bytes) -> str:
        solver_calls.append(image)
        return "ABCD"

    posts: list[dict] = []

    class Sess:
        def __init__(self):
            self.headers = {}

        def get(self, url, **kw):
            if "checkNeedCaptcha" in url:
                return _Resp(json_data={"isNeed": True})
            if "getCaptcha" in url:
                return _Resp(content=b"\xff\xd8FAKEIMAGE")
            if "stdDetail" in url:
                return _Resp(text="姓名 性别")  # protected page = success
            return _Resp(text=CAS_PAGE_HTML)

        def post(self, url, **kw):
            posts.append(kw.get("data") or {})
            return _Resp(text="<html>logged in</html>")

        def close(self):
            pass

    monkeypatch.setattr(cm.requests, "Session", Sess)

    r = check_credentials("u", "p", captcha_solver=fake_solver)
    assert r.status == "valid"
    assert solver_calls == [b"\xff\xd8FAKEIMAGE"]
    assert posts[0]["captcha"] == "ABCD"


def test_check_credentials_solver_wrong_then_invalid(monkeypatch) -> None:
    """Captcha rejected once → solver called again; then wrong password → invalid."""
    import skd_login.client as cm

    solver_calls: list[bytes] = []

    def fake_solver(image: bytes) -> str:
        solver_calls.append(image)
        return f"TRY{len(solver_calls)}"

    post_count = {"n": 0}

    class Sess:
        def __init__(self):
            self.headers = {}

        def get(self, url, **kw):
            if "checkNeedCaptcha" in url:
                return _Resp(json_data={"isNeed": True})
            if "getCaptcha" in url:
                return _Resp(content=b"img" + str(len(solver_calls)).encode())
            if "stdDetail" in url:
                return _Resp(text="login")
            return _Resp(text=CAS_PAGE_HTML)

        def post(self, url, **kw):
            post_count["n"] += 1
            if post_count["n"] == 1:
                # First captcha attempt: server says captcha wrong
                return _Resp(text="<html>验证码错误</html>")
            # Second attempt: wrong password
            return _Resp(text="<html>您提供的用户名或者密码有误</html>")

        def close(self):
            pass

    monkeypatch.setattr(cm.requests, "Session", Sess)

    r = check_credentials(
        "u", "p", captcha_solver=fake_solver, captcha_max_retries=3
    )
    assert r.status == "invalid"
    assert len(solver_calls) == 2  # retried once, then wrong-password takes over


def test_check_credentials_solver_exhausts_retries(monkeypatch) -> None:
    import skd_login.client as cm

    def always_wrong_solver(image: bytes) -> str:
        return "WRONG"

    class Sess:
        def __init__(self):
            self.headers = {}

        def get(self, url, **kw):
            if "checkNeedCaptcha" in url:
                return _Resp(json_data={"isNeed": True})
            if "getCaptcha" in url:
                return _Resp(content=b"img")
            return _Resp(text=CAS_PAGE_HTML)

        def post(self, url, **kw):
            return _Resp(text="<html>验证码错误</html>")

        def close(self):
            pass

    monkeypatch.setattr(cm.requests, "Session", Sess)

    r = check_credentials(
        "u", "p", captcha_solver=always_wrong_solver, captcha_max_retries=2
    )
    assert r.status == "error"
    assert "captcha solver" in (r.detail or "").lower()


def test_check_credentials_solver_raises(monkeypatch) -> None:
    import skd_login.client as cm

    def broken_solver(image: bytes) -> str:
        raise RuntimeError("ocr backend down")

    class Sess:
        def __init__(self):
            self.headers = {}

        def get(self, url, **kw):
            if "checkNeedCaptcha" in url:
                return _Resp(json_data={"isNeed": True})
            if "getCaptcha" in url:
                return _Resp(content=b"img")
            return _Resp(text=CAS_PAGE_HTML)

        def post(self, url, **kw):
            return _Resp()

        def close(self):
            pass

    monkeypatch.setattr(cm.requests, "Session", Sess)

    r = check_credentials("u", "p", captcha_solver=broken_solver)
    assert r.status == "error"
    assert "captcha solver failed" in (r.detail or "")


# ---------------------------------------------------------------------------
# SKDLoginClient.login() with captcha solver
# ---------------------------------------------------------------------------

def test_login_no_solver_raises_when_captcha_required(monkeypatch) -> None:
    """Pre-existing behavior preserved when no solver is configured."""
    client = SKDLoginClient(username="u", password="p", max_retries=1)

    class Sess:
        cookies = type("C", (), {"update": lambda self, *a, **k: None,
                                  "__iter__": lambda self: iter([]),
                                  "clear": lambda *a, **k: None})()
        headers: dict = {}

        def get(self, url, **kw):
            if "checkNeedCaptcha" in url:
                return _Resp(json_data={"isNeed": True})
            return _Resp(text=CAS_PAGE_HTML, url=url)

        def post(self, url, **kw):
            return _Resp()

        def close(self):
            pass

    client.session = Sess()  # type: ignore[assignment]
    with pytest.raises(RuntimeError, match=r"captcha_solver"):
        client.login()


def test_login_with_solver_includes_captcha_in_form(monkeypatch) -> None:
    posts: list[dict] = []

    def solver(image: bytes) -> str:
        return "SOLVED"

    client = SKDLoginClient(
        username="u", password="p",
        max_retries=1, captcha_solver=solver,
    )

    class Sess:
        cookies = type("C", (), {"update": lambda self, *a, **k: None,
                                  "__iter__": lambda self: iter([]),
                                  "clear": lambda *a, **k: None})()
        headers: dict = {}

        def get(self, url, **kw):
            if "checkNeedCaptcha" in url:
                return _Resp(json_data={"isNeed": True})
            if "getCaptcha" in url:
                return _Resp(content=b"x")
            if "stdDetail" in url:
                return _Resp(text="姓名 性别")
            return _Resp(text=CAS_PAGE_HTML, url=url)

        def post(self, url, **kw):
            posts.append(kw.get("data") or {})
            return _Resp(text="logged in")

        def close(self):
            pass

    client.session = Sess()  # type: ignore[assignment]
    assert client.login() is True
    assert posts[0]["captcha"] == "SOLVED"


# ---------------------------------------------------------------------------
# validate_credentials forwards captcha_solver
# ---------------------------------------------------------------------------

def test_validate_credentials_forwards_solver(monkeypatch) -> None:
    import skd_login.client as cm

    captured = {}

    def fake_check(u, p, *, timeout, captcha_solver):
        captured["solver"] = captcha_solver
        return CredentialCheckResult(u, "valid")

    monkeypatch.setattr(cm, "check_credentials", fake_check)

    my_solver = lambda b: "x"
    assert validate_credentials("u", "p", captcha_solver=my_solver) is True
    assert captured["solver"] is my_solver
