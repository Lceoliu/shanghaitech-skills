"""Credential loading and session-state serialization."""

from __future__ import annotations

import configparser
import json
import os
from pathlib import Path
from typing import Any

from requests.cookies import RequestsCookieJar, create_cookie

# Environment variable names
ENV_USERNAME = "SKD_USERNAME"
ENV_PASSWORD = "SKD_PASSWORD"


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------

def load_credentials_from_env(
    *,
    username_var: str = ENV_USERNAME,
    password_var: str = ENV_PASSWORD,
) -> tuple[str, str]:
    """Read ``(username, password)`` from environment variables.

    Raises :class:`ValueError` if either variable is missing or empty.
    """
    username = os.environ.get(username_var, "").strip()
    password = os.environ.get(password_var, "").strip()
    if not username or not password:
        raise ValueError(
            f"Environment variables {username_var} and {password_var} "
            f"must both be set and non-empty."
        )
    return username, password


def load_credentials(path: str | Path) -> tuple[str, str]:
    """Read ``(username, password)`` from *path*.

    Supported formats: INI ``[user_info]``, JSON ``{"username", "password"}``,
    or legacy two-line plain text.
    """
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Credential file not found: {config_path}")

    # INI
    parser = configparser.ConfigParser()
    try:
        parser.read(config_path, encoding="utf-8")
        if parser.has_section("user_info"):
            username = parser.get("user_info", "username", fallback="").strip()
            password = parser.get("user_info", "password", fallback="").strip()
            if username and password:
                return username, password
    except configparser.Error:
        pass

    # JSON
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError):
        payload = None
    if isinstance(payload, dict):
        username = str(payload.get("username", "")).strip()
        password = str(payload.get("password", "")).strip()
        if username and password:
            return username, password

    # Legacy two-line text
    lines = config_path.read_text(encoding="utf-8").splitlines()
    if len(lines) >= 2:
        username = lines[0].strip().replace("Username = ", "").replace('"', "")
        password = lines[1].strip().replace("Password = ", "").replace('"', "")
        if username and password:
            return username, password

    raise ValueError(f"Unsupported credential file format: {config_path}")


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

def dump_session_state(
    path: str | Path,
    cookies: RequestsCookieJar,
    *,
    username: str | None = None,
    password: str | None = None,
    include_credentials: bool = False,
    metadata: dict[str, Any] | None = None,
) -> Path:
    """Serialize session cookies (and optionally credentials) to *path*."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)

    cookie_list = [
        {
            "name": c.name,
            "value": c.value,
            "domain": c.domain,
            "path": c.path,
            "expires": c.expires,
            "secure": c.secure,
            "rest": dict(c._rest or {}),
        }
        for c in cookies
    ]

    payload: dict[str, Any] = {
        "cookies": cookie_list,
        "metadata": metadata or {},
    }
    if include_credentials:
        payload["username"] = username or ""
        payload["password"] = password or ""

    output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output


def load_session_state(path: str | Path) -> dict[str, Any]:
    """Deserialize the JSON session-state file at *path*."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Session state file not found: {p}")
    payload = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Invalid session state payload: {p}")
    return payload


def restore_cookies(payload: dict[str, Any]) -> RequestsCookieJar:
    """Rebuild a ``RequestsCookieJar`` from a deserialized session-state dict."""
    raw = payload.get("cookies", [])
    if not isinstance(raw, list):
        raise ValueError("Invalid cookies payload in session state")

    jar = RequestsCookieJar()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Invalid cookie entry in session state")
        jar.set_cookie(
            create_cookie(
                name=item["name"],
                value=item["value"],
                domain=item.get("domain", ""),
                path=item.get("path", "/"),
                secure=bool(item.get("secure", False)),
                expires=item.get("expires"),
                rest=item.get("rest", {}),
            )
        )
    return jar
