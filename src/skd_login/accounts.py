"""Configure local account aliases; keep their passwords in the OS credential store."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

ENDPOINTS = {
    "ids": "https://ids.shanghaitech.edu.cn",
    "campus-mail": "imaps://imap.shanghaitech.edu.cn:993",
    "hydro": None,
    "piazza": "https://piazza.com",
    "gradescope": "https://www.gradescope.com",
}
NATIVE_BACKENDS = {
    "win32": "keyring.backends.Windows.WinVaultKeyring",
    "darwin": "keyring.backends.macOS.Keyring",
    "linux": "keyring.backends.SecretService.Keyring",
}


class AccountError(RuntimeError):
    """A missing or invalid local account binding."""


@dataclass(frozen=True)
class Account:
    provider: str
    profile: str
    username: str
    base_url: str
    password: str = field(repr=False)


def _profile_path(provider: str, profile: str) -> Path:
    if provider not in ENDPOINTS:
        raise AccountError(f"Unknown account provider: {provider}")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", profile):
        raise AccountError("A profile alias must be 1–40 letters, digits, underscores or hyphens.")
    location = os.environ.get("SKD_ACCOUNTS_DIR")
    if location:
        home = Path(location).expanduser()
    elif sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        home = Path(os.environ["LOCALAPPDATA"]) / "ShanghaiTechSkills" / "accounts"
    else:
        home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "shanghaitech-skills" / "accounts"
    return home / provider / (profile.lower() + ".json")


def is_configured(provider: str, profile: str = "default") -> bool:
    return _profile_path(provider, profile).is_file()


def _endpoint(provider: str, supplied: str | None) -> str:
    fixed = ENDPOINTS[provider]
    if fixed:
        if supplied not in (None, fixed):
            raise AccountError(f"{provider} uses its fixed official endpoint.")
        return fixed
    if not supplied or any(ch.isspace() or ch == "\\" for ch in supplied):
        raise AccountError("Hydro needs an HTTPS instance URL, optionally ending in /d/DOMAIN.")
    try:
        parsed = urlsplit(supplied)
        port = parsed.port
    except ValueError as error:
        raise AccountError("Invalid Hydro instance URL.") from error
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
        or parsed.query or parsed.fragment or (port is not None and not 1 <= port <= 65535)
    ):
        raise AccountError("Hydro needs an HTTPS instance URL without user info, query or fragment.")
    return urlunsplit(("https", parsed.netloc.lower(), parsed.path.rstrip("/"), "", ""))


def _backend():
    try:
        from keyring.core import load_keyring
    except ImportError as error:
        raise AccountError('Install the local runtime with the "accounts" extra first.') from error
    name = NATIVE_BACKENDS.get(sys.platform)
    if name is None:
        raise AccountError("No supported system credential store on this host.")
    try:
        return load_keyring(name)
    except (ImportError, RuntimeError, ValueError) as error:
        raise AccountError("The OS credential store is unavailable or locked; no plaintext fallback is used.") from error


def _service(provider: str, profile: str, base_url: str) -> str:
    return f"ShanghaiTechSkills/{provider}/{profile.lower()}/{base_url}"


def _identity(provider: str, profile: str) -> tuple[str, str]:
    path = _profile_path(provider, profile)
    if not path.is_file():
        raise AccountError(f"Configure {provider}/{profile} once in a local terminal before using it.")
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
        return metadata["username"], _endpoint(provider, metadata["base_url"])
    except (KeyError, TypeError, ValueError) as error:
        raise AccountError(f"Invalid local profile {provider}/{profile}; remove the broken profile file and configure it again locally.") from error


def get_account(provider: str, profile: str = "default") -> Account:
    username, base_url = _identity(provider, profile)
    secret = _backend().get_password(_service(provider, profile, base_url), username)
    if not secret:
        raise AccountError(f"No credential for {provider}/{profile}; reauthorize only this profile locally.")
    return Account(provider, profile.lower(), username, base_url, secret)


def save_account(provider: str, profile: str, username: str, password: str, *, url: str | None = None) -> None:
    path = _profile_path(provider, profile)
    base_url = _endpoint(provider, url)
    username = username.strip()
    if not username or not password:
        raise AccountError("An account name and a nonempty password are required.")
    store = _backend()
    service = _service(provider, profile, base_url)
    previous = _identity(provider, profile) if path.is_file() else None
    store.set_password(service, username, password)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"username": username, "base_url": base_url}, ensure_ascii=False) + "\n", encoding="utf-8")
    if previous and previous != (username, base_url):
        old_user, old_url = previous
        old_service = _service(provider, profile, old_url)
        if store.get_password(old_service, old_user) is not None:
            store.delete_password(old_service, old_user)


def forget_account(provider: str, profile: str = "default") -> None:
    username, base_url = _identity(provider, profile)
    store = _backend()
    service = _service(provider, profile, base_url)
    if store.get_password(service, username) is not None:
        store.delete_password(service, username)
    _profile_path(provider, profile).unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("configure", "check", "forget"):
        sub = commands.add_parser(action)
        sub.add_argument("provider", choices=ENDPOINTS)
        sub.add_argument("--profile", default="default")
        if action == "configure":
            sub.add_argument("--url", help="Only for a Hydro instance")
    args = parser.parse_args()
    try:
        if args.command == "configure":
            _profile_path(args.provider, args.profile)
            _endpoint(args.provider, args.url)
            _backend()
            if not (sys.stdin.isatty() and sys.stderr.isatty()):
                raise AccountError("Run configure in an interactive local terminal. Do not send passwords in chat or pipes.")
            username = input("Account: ")
            password = getpass.getpass("Password (hidden): ")
            save_account(args.provider, args.profile, username, password, url=args.url)
        elif args.command == "check":
            get_account(args.provider, args.profile)
        else:
            forget_account(args.provider, args.profile)
    except AccountError as error:
        parser.exit(1, f"{error}\n")
    print(f"{args.provider}/{args.profile}: {'removed' if args.command == 'forget' else 'configured'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
