"""Shared test fixtures."""

from __future__ import annotations

import os

import pytest

from skd_login import SKDLoginClient


@pytest.fixture()
def client() -> SKDLoginClient:
    """Lightweight client with dummy credentials (no network)."""
    return SKDLoginClient(username="alice", password="secret")


def _have_real_credentials() -> bool:
    env_credentials = bool(
        os.environ.get("SKD_USERNAME", "").strip()
        and os.environ.get("SKD_PASSWORD", "").strip()
    )
    credential_path = os.environ.get("SKD_CREDENTIAL_PATH", "").strip()
    return env_credentials or bool(credential_path and os.path.isfile(credential_path))


requires_credentials = pytest.mark.skipif(
    not _have_real_credentials(),
    reason="SKD_USERNAME / SKD_PASSWORD env vars not set",
)


@pytest.fixture()
def real_client() -> SKDLoginClient:
    """Client initialised from env vars or a local credential file."""
    credential_path = os.environ.get("SKD_CREDENTIAL_PATH", "").strip()
    c = SKDLoginClient(credential_path=credential_path or None)
    if not credential_path:
        c.load_credentials_from_env()
    return c
