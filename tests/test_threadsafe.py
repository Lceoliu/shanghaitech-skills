"""Tests for ThreadSafeClient."""

from __future__ import annotations

import threading
import time

from skd_login import SKDLoginClient, ThreadSafeClient


def test_proxies_properties() -> None:
    base = SKDLoginClient(username="alice", password="secret")
    safe = ThreadSafeClient(base)
    assert safe.username == "alice"
    assert safe.password == "secret"
    assert safe.is_logged_in is False
    assert safe.session is base.session


def test_construct_with_kwargs() -> None:
    safe = ThreadSafeClient(username="bob", password="pw")
    assert safe.client.username == "bob"
    assert safe.client.password == "pw"


def test_load_credentials_from_env(monkeypatch) -> None:
    monkeypatch.setenv("SKD_USERNAME", "env_user")
    monkeypatch.setenv("SKD_PASSWORD", "env_pass")
    safe = ThreadSafeClient()
    u, p = safe.load_credentials_from_env()
    assert (u, p) == ("env_user", "env_pass")
    assert safe.username == "env_user"


def test_guarded_relogin_respects_cooldown() -> None:
    base = SKDLoginClient(username="alice", password="secret")
    safe = ThreadSafeClient(base, relogin_cooldown=100.0)

    login_calls = []
    base.login = lambda u=None, p=None: login_calls.append(1) or True  # type: ignore[method-assign]

    # First call should go through
    assert safe._guarded_relogin(force=True) is True
    assert len(login_calls) == 1

    # Second call within cooldown should be blocked
    assert safe._guarded_relogin() is False
    assert len(login_calls) == 1


def test_guarded_relogin_lock_prevents_concurrent() -> None:
    base = SKDLoginClient(username="alice", password="secret")
    safe = ThreadSafeClient(base, relogin_cooldown=0.0)

    entered = threading.Event()
    proceed = threading.Event()
    results: list[bool] = []

    def slow_login(u=None, p=None):
        entered.set()        # signal that lock is held
        proceed.wait(5)      # block until the other thread has tried
        return True

    base.login = slow_login  # type: ignore[method-assign]

    def first():
        results.append(safe._guarded_relogin(force=True))

    def second():
        entered.wait(5)      # wait until first thread holds the lock
        results.append(safe._guarded_relogin(force=True))
        proceed.set()        # let the first thread finish

    t1 = threading.Thread(target=first)
    t2 = threading.Thread(target=second)
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    # First thread succeeds, second fails to acquire the non-blocking lock
    assert sorted(results) == [False, True]


def test_delegated_methods_reach_client() -> None:
    base = SKDLoginClient(username="alice", password="secret")
    safe = ThreadSafeClient(base)

    # validate_session delegates
    called = []
    base.validate_session = lambda: called.append(1) or True  # type: ignore[method-assign]
    assert safe.validate_session() is True
    assert len(called) == 1

    # close delegates
    base.close = lambda: called.append("close")  # type: ignore[method-assign]
    safe.close()
    assert "close" in called
