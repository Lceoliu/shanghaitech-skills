"""Tests for the lean authentication-only public surface."""

from __future__ import annotations

from skd_login.core import SKDLoginClient, ThreadSafeClient, validate_credentials


def test_core_surface_exports_login_primitives() -> None:
    client = SKDLoginClient(username="u", password="p")
    assert client.username == "u"
    assert ThreadSafeClient is not None
    assert callable(validate_credentials)
