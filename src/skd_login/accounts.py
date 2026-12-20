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
    "campus-mail-web": "https://mail.shanghaitech.edu.cn",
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


def _windows_local_appdata() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "Local AppData")
        if isinstance(value, str) and value.strip():
            return Path(value.strip())
    except OSError:
        pass
    env_local = os.environ.get("LOCALAPPDATA")
    return Path(env_local) if env_local else None


def _accounts_root() -> Path:
    location = os.environ.get("SKD_ACCOUNTS_DIR")
    if location:
        return Path(location).expanduser()
    win_local = _windows_local_appdata()
    if win_local is not None:
        return win_local / "ShanghaiTechSkills" / "accounts"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "shanghaitech-skills" / "accounts"


def _profile_path(provider: str, profile: str) -> Path:
    if provider not in ENDPOINTS:
        raise AccountError(f"Unknown account provider: {provider}")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", profile):
        raise AccountError("A profile alias must be 1–40 letters, digits, underscores or hyphens.")
    return _accounts_root() / provider / (profile.lower() + ".json")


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


def list_configured_accounts() -> list[dict[str, object]]:
    """Return metadata and secret-presence flags for all configured account profiles."""
    root = _accounts_root()
    try:
        store = _backend()
    except AccountError:
        store = None

    records: list[dict[str, object]] = []
    for provider in ENDPOINTS:
        provider_dir = root / provider
        if not provider_dir.is_dir():
            continue
        for path in sorted(provider_dir.glob("*.json")):
            profile = path.stem.lower()
            try:
                metadata = json.loads(path.read_text(encoding="utf-8"))
                username = str(metadata["username"])
                base_url = _endpoint(provider, metadata["base_url"])
            except (OSError, KeyError, TypeError, ValueError, AccountError):
                continue
            has_secret = False
            if store is not None:
                try:
                    has_secret = bool(store.get_password(_service(provider, profile, base_url), username))
                except (AccountError, RuntimeError, OSError):
                    has_secret = False
            records.append(
                {
                    "provider": provider,
                    "profile": profile,
                    "username": username,
                    "base_url": base_url,
                    "has_secret": has_secret,
                }
            )
    records.sort(key=lambda item: (str(item["provider"]), str(item["profile"])))
    return records


def run_setup(
    *,
    input_fn=input,
    secret_fn=getpass.getpass,
    print_fn=print,
    skip_mail: bool = False,
) -> list[str]:
    """Interactively configure the two primary credential pairs (IDS and campus mail)."""
    _backend()
    saved: list[str] = []

    print_fn("=== 第一步：配置 IDS 统一身份认证 ===")
    print_fn("用于 EAMS 教务、Blackboard、E 云课堂、EPAN 网盘、eGate、OA。")
    ids_exists = is_configured("ids", "default")
    if ids_exists:
        print_fn("检测到已存在 ids/default，直接回车将保留现有配置。")
    username = input_fn("IDS 学号: ").strip()
    if username:
        password = secret_fn("IDS 密码 (不显示): ")
        save_account("ids", "default", username, password)
        saved.append("ids/default")
    elif not ids_exists:
        print_fn("已跳过 IDS 配置（后续可重新运行 setup）。")

    if not skip_mail:
        print_fn("")
        print_fn("=== 第二步：配置上科大校邮 ===")
        print_fn("仅校邮使用独立密码（IMAP 客户端专用密码或邮箱账号密码），其余校内平台均复用 IDS。")
        print_fn("如果先填了网页登录密码，后续可运行 campus_mail.py setup-imap 自动辅助生成并保存 IMAP 专用密码。")
        if is_configured("campus-mail", "default"):
            print_fn("检测到已存在 campus-mail/default，直接回车将保留现有配置。")
        mail_user = input_fn("校邮账号 (回车跳过/保留现有): ").strip()
        if mail_user:
            mail_pass = secret_fn("校邮密码 (不显示): ")
            save_account("campus-mail", "default", mail_user, mail_pass)
            saved.append("campus-mail/default")
        else:
            print_fn("已跳过/保留校邮配置。")

    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    setup_parser = commands.add_parser("setup", help="Configure the two core credentials (IDS and campus mail)")
    setup_parser.add_argument("--skip-mail", action="store_true", help="Only configure IDS")
    status_parser = commands.add_parser("status", help="List configured account profiles without revealing secrets")
    status_parser.add_argument("--json", action="store_true", help="Print status as JSON")
    for action in ("configure", "check", "forget"):
        sub = commands.add_parser(action)
        sub.add_argument("provider", choices=ENDPOINTS)
        sub.add_argument("--profile", default="default")
        if action == "configure":
            sub.add_argument("--url", help="Only for a Hydro instance")
    args = parser.parse_args()
    try:
        if args.command == "setup":
            if not (sys.stdin.isatty() and sys.stderr.isatty()):
                raise AccountError("Run setup in an interactive local terminal. Do not send passwords in chat or pipes.")
            saved = run_setup(skip_mail=args.skip_mail)
            print(f"Configured: {', '.join(saved)}" if saved else "No accounts changed.")
            return 0
        if args.command == "status":
            records = list_configured_accounts()
            if args.json:
                print(json.dumps(records, ensure_ascii=False, indent=2))
            elif not records:
                print("No accounts configured. Run: python -m skd_login.accounts setup")
            else:
                print(f"{'PROVIDER':<14} {'PROFILE':<12} {'USERNAME':<24} {'SECRET':<8} ENDPOINT")
                for row in records:
                    secret_state = "ok" if row["has_secret"] else "missing"
                    print(f"{row['provider']:<14} {row['profile']:<12} {row['username']:<24} {secret_state:<8} {row['base_url']}")
            return 0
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
