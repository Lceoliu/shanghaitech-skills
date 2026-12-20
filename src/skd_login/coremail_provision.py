"""Assist the user in generating and storing a Coremail IMAP client-specific password."""

from __future__ import annotations

import getpass
import imaplib
import re
import ssl
import time
from typing import Any

from .accounts import Account, AccountError, get_account, is_configured, save_account

WEBMAIL_URL = "https://mail.shanghaitech.edu.cn/"
IMAP_HOST = "imap.shanghaitech.edu.cn"
IMAP_PORT = 993

_CLIENT_PWD_PATTERN = re.compile(r"(?<![A-Za-z0-9!@#$%^&*_\-+=?~])([A-Za-z0-9!@#$%^&*_\-+=?~]{16})(?![A-Za-z0-9!@#$%^&*_\-+=?~])")
_EXCLUDE_WORDS = {
    "shanghaitech",
    "clientpassword",
    "authorization",
    "authentication",
}


def verify_imap_login(
    username: str,
    password: str,
    *,
    host: str = IMAP_HOST,
    port: int = IMAP_PORT,
    timeout: float = 15.0,
) -> bool:
    """Verify official IMAP/TLS login without altering mailbox state."""
    try:
        with imaplib.IMAP4_SSL(
            host,
            port,
            ssl_context=ssl.create_default_context(),
            timeout=timeout,
        ) as connection:
            connection.login(username, password)
            status, _ = connection.select("INBOX", readonly=True)
            return status == "OK"
    except (OSError, imaplib.IMAP4.error):
        return False


def extract_client_password_from_text(text: str) -> str | None:
    """Extract Coremail's generated 16-character client-specific password from dialog text."""
    if not text:
        return None
    # Prefer lines explicitly containing password-related labels
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    prioritized = [line for line in lines if any(k in line for k in ("专用密码", "密码", "Password", "password"))]
    for candidate_text in (*prioritized, text):
        for match in _CLIENT_PWD_PATTERN.finditer(candidate_text):
            token = match.group(1)
            if token.lower() in _EXCLUDE_WORDS:
                continue
            if re.fullmatch(r"\d{16}", token):
                continue
            return token
    return None


def save_provisioned_imap_credentials(
    *,
    username: str,
    web_password: str | None,
    imap_password: str,
    imap_profile: str = "default",
    web_profile: str = "default",
) -> dict[str, Any]:
    """Persist IMAP password in campus-mail and back up webmail password in campus-mail-web."""
    if not username or not imap_password:
        raise AccountError("Username and non-empty IMAP password are required.")
    backed_up_web = False
    if web_password and web_password != imap_password:
        save_account("campus-mail-web", web_profile, username, web_password)
        backed_up_web = True
    save_account("campus-mail", imap_profile, username, imap_password)
    return {
        "username": username,
        "imap_profile": imap_profile,
        "web_profile": web_profile if backed_up_web else None,
        "web_password_backed_up": backed_up_web,
    }


def _resolve_webmail_account(web_profile: str, imap_profile: str) -> Account:
    if is_configured("campus-mail-web", web_profile):
        return get_account("campus-mail-web", web_profile)
    if is_configured("campus-mail", imap_profile):
        return get_account("campus-mail", imap_profile)
    raise AccountError(
        "No campus-mail credentials found. Run 'python -m skd_login.accounts setup' first."
    )


def _is_logged_in_url(url: str) -> bool:
    lower = url.lower()
    return lower.startswith(WEBMAIL_URL) and "sid=" in lower and any(
        marker in lower for marker in ("main.jsp", "/js6/", "/xt/", "/coremail/xt")
    )


def _click_first_visible(page: Any, selectors: tuple[str, ...], timeout_ms: int = 4000) -> bool:
    for selector in selectors:
        try:
            locator = page.locator(selector).first
            if locator.count() > 0 and locator.is_visible(timeout=timeout_ms):
                locator.click(timeout=timeout_ms)
                return True
        except Exception:
            continue
    return False


def _try_auto_generate_in_browser(page: Any, label: str) -> str | None:
    """Best-effort navigation through Coremail 设置 -> 安全设置 -> 客户端专用密码."""
    # Open 设置
    _click_first_visible(
        page,
        (
            "text=设置",
            "a:has-text('设置')",
            "button:has-text('设置')",
            "[title='设置']",
        ),
        timeout_ms=5000,
    )
    page.wait_for_timeout(1200)

    # Open 安全设置
    _click_first_visible(
        page,
        (
            "text=安全设置",
            "a:has-text('安全设置')",
            "li:has-text('安全设置')",
        ),
        timeout_ms=5000,
    )
    page.wait_for_timeout(1000)

    # Open 客户端专用密码
    _click_first_visible(
        page,
        (
            "text=客户端专用密码",
            "a:has-text('客户端专用密码')",
            "li:has-text('客户端专用密码')",
        ),
        timeout_ms=5000,
    )
    page.wait_for_timeout(1000)

    # Click 生成专用密码
    clicked_gen = _click_first_visible(
        page,
        (
            "button:has-text('生成专用密码')",
            "a:has-text('生成专用密码')",
            "text=生成专用密码",
        ),
        timeout_ms=5000,
    )
    if not clicked_gen:
        return None
    page.wait_for_timeout(800)

    # Fill label if dialog input is present
    for sel in ("input[type='text']", "input[placeholder*='名称']"):
        try:
            box = page.locator(sel).last
            if box.count() > 0 and box.is_visible(timeout=2000):
                box.fill(label)
                break
        except Exception:
            continue

    _click_first_visible(
        page,
        (
            "button:has-text('确定')",
            "button:has-text('生成')",
            "a:has-text('确定')",
            "input[type='submit']",
        ),
        timeout_ms=4000,
    )
    page.wait_for_timeout(1200)

    # Try extracting from visible dialog / modal first, then full body
    for container_sel in ("[role='dialog']", ".u-dialog", ".modal", ".popup", "body"):
        try:
            loc = page.locator(container_sel).last
            if loc.count() > 0:
                text = loc.inner_text(timeout=3000)
                found = extract_client_password_from_text(text)
                if found:
                    return found
        except Exception:
            continue
    return None


def provision_coremail_imap_password(
    *,
    web_profile: str = "default",
    imap_profile: str = "default",
    label: str = "ShanghaiTechSkills",
    timeout_seconds: int = 180,
) -> dict[str, Any]:
    """Open visible browser, let user finish SMS 2FA if required, then store IMAP client password."""
    account = _resolve_webmail_account(web_profile, imap_profile)
    uid_local = account.username.split("@")[0] if "@" in account.username else account.username

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise AccountError("Playwright is required for setup-imap. Install 'playwright' first.") from error

    print(f"正在打开校邮网页登录：{WEBMAIL_URL}")
    print("如弹出短信二次验证（FA_NEED_VERIFY_CELL）或验证码，请仅在打开的浏览器窗口中手动完成验证。")
    print("脚本不会绕过任何验证码或二次验证；登录完成后会自动尝试生成并保存客户端专用密码。")

    generated: str | None = None
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        try:
            context = browser.new_context()
            page = context.new_page()
            page.goto(WEBMAIL_URL, wait_until="domcontentloaded", timeout=30_000)
            if not page.url.startswith(WEBMAIL_URL):
                raise AccountError("未进入官方校邮页面，已停止自动填充。")

            # Auto-fill username and password from OS credential store
            try:
                page.locator("#uid, input[name='uid']").first.fill(uid_local, timeout=5000)
                pw_input = page.locator("input[type='password']").first
                pw_input.fill(account.password, timeout=5000)
                pw_input.press("Enter")
            except Exception:
                print("未能自动填充登录表单，请在浏览器中手动完成登录。")

            deadline = time.monotonic() + max(30, timeout_seconds)
            logged_in = False
            while time.monotonic() < deadline:
                if _is_logged_in_url(page.url):
                    logged_in = True
                    break
                page.wait_for_timeout(1000)

            if not logged_in:
                raise AccountError("等待校邮网页登录超时，请重新运行 setup-imap。")

            print("检测到已进入校邮，正在尝试自动打开【设置 -> 安全设置 -> 客户端专用密码】...")
            page.wait_for_timeout(1500)
            generated = _try_auto_generate_in_browser(page, label)
            if not generated:
                print("未能自动提取新生成的 16 位客户端专用密码。")
                print("请在当前浏览器中手动点击【设置 -> 安全设置 -> 客户端专用密码 -> 生成专用密码】，然后粘贴到下方（输入隐藏）。")
                pasted = getpass.getpass("16 位客户端专用密码 (隐藏输入): ").strip()
                if not pasted:
                    raise AccountError("未输入客户端专用密码，已取消保存。")
                generated = pasted
        finally:
            browser.close()

    if not verify_imap_login(account.username, generated):
        raise AccountError("IMAP 只读登录验证未通过，未修改本机账号档案。")
    saved = save_provisioned_imap_credentials(
        username=account.username,
        web_password=account.password,
        imap_password=generated,
        imap_profile=imap_profile,
        web_profile=web_profile,
    )
    return {
        "status": "ok",
        **saved,
        "imap_verified": True,
    }
