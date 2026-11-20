"""Lean public surface for authentication-only usage."""

from __future__ import annotations

from ._captcha import (
    CaptchaSolver,
    default_ddddocr_solver,
    fetch_captcha_image,
)
from ._persistence import (
    dump_session_state,
    load_credentials,
    load_credentials_from_env,
    load_session_state,
    restore_cookies,
)
from .client import (
    CredentialCheckResult,
    CredentialStatus,
    SKDLoginClient,
    check_credentials,
    validate_credentials,
    validate_credentials_batch,
)
from .threadsafe import ThreadSafeClient

__all__ = [
    "SKDLoginClient",
    "ThreadSafeClient",
    "CredentialCheckResult",
    "CredentialStatus",
    "check_credentials",
    "validate_credentials",
    "validate_credentials_batch",
    "CaptchaSolver",
    "default_ddddocr_solver",
    "fetch_captcha_image",
    "dump_session_state",
    "load_credentials",
    "load_credentials_from_env",
    "load_session_state",
    "restore_cookies",
]
