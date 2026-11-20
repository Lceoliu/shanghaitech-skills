"""ShanghaiTech CAS/EAMS login core.

The default ``skd-login`` package intentionally exposes only authentication,
session persistence, credential checks, captcha hooks, and thread-safety
helpers.  Campus service integrations live in the separate
``skd-login-components`` package.
"""

from __future__ import annotations

from .core import (
    CaptchaSolver,
    CredentialCheckResult,
    CredentialStatus,
    SKDLoginClient,
    ThreadSafeClient,
    check_credentials,
    default_ddddocr_solver,
    dump_session_state,
    fetch_captcha_image,
    load_credentials,
    load_credentials_from_env,
    load_session_state,
    restore_cookies,
    validate_credentials,
    validate_credentials_batch,
)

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
