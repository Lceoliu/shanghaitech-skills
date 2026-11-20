"""Synchronous, single-threaded CAS/EAMS login client."""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Literal

import bs4
import requests

from ._captcha import CaptchaSolver, fetch_captcha_image
from ._constants import (
    CAS_CAPTCHA_CHECK_URL,
    CAS_LOGIN_URL,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT,
    DESKTOP_HEADERS,
    EAMS_STUDENT_INFO_URL,
    SSO_COOKIE_DOMAINS,
)
from ._crypto import encrypt_password
from ._persistence import (
    dump_session_state,
    load_credentials,
    load_credentials_from_env,
    load_session_state,
    restore_cookies,
)

log = logging.getLogger(__name__)


class SKDLoginClient:
    """Reusable ShanghaiTech CAS/EAMS login client.

    This class is **not** thread-safe.  For concurrent use, see
    :class:`~skd_login.ThreadSafeClient`.
    """

    def __init__(
        self,
        username: str | None = None,
        password: str | None = None,
        *,
        credential_path: str | Path | None = None,
        session_state_path: str | Path | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        captcha_solver: CaptchaSolver | None = None,
        captcha_max_retries: int = 3,
    ) -> None:
        self.username = username
        self.password = password
        self.credential_path = Path(credential_path) if credential_path else None
        self.session_state_path = (
            Path(session_state_path) if session_state_path else None
        )
        self.timeout = timeout
        self.max_retries = max_retries
        self.captcha_solver = captcha_solver
        self.captcha_max_retries = captcha_max_retries

        self.session = requests.Session()
        self.session.headers.update(DESKTOP_HEADERS)

        self.is_logged_in = False

    # ------------------------------------------------------------------
    # Credentials
    # ------------------------------------------------------------------

    def load_credentials_from_file(
        self, path: str | Path | None = None
    ) -> tuple[str, str]:
        source = Path(path) if path else self.credential_path
        if source is None:
            raise ValueError("credential_path is not set")
        self.username, self.password = load_credentials(source)
        return self.username, self.password

    # ------------------------------------------------------------------
    # Session persistence
    # ------------------------------------------------------------------

    def load_session_state(self, path: str | Path | None = None) -> bool:
        source = Path(path) if path else self.session_state_path
        if source is None:
            raise ValueError("session_state_path is not set")

        payload = load_session_state(source)
        self.session.cookies = restore_cookies(payload)

        for key in ("username", "password"):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                setattr(self, key, val.strip())

        self.is_logged_in = self.validate_session()
        return self.is_logged_in

    def save_session_state(
        self,
        path: str | Path | None = None,
        *,
        include_credentials: bool = False,
        extra_metadata: dict[str, Any] | None = None,
    ) -> Path:
        target = Path(path) if path else self.session_state_path
        if target is None:
            raise ValueError("session_state_path is not set")
        metadata: dict[str, Any] = {"is_logged_in": self.is_logged_in}
        if extra_metadata:
            metadata.update(extra_metadata)
        return dump_session_state(
            target,
            self.session.cookies,
            username=self.username,
            password=self.password,
            include_credentials=include_credentials,
            metadata=metadata,
        )

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------

    def login(
        self,
        username: str | None = None,
        password: str | None = None,
    ) -> bool:
        if username is not None:
            self.username = username
        if password is not None:
            self.password = password
        self._ensure_credentials()

        self.is_logged_in = False
        form = self._new_login_form()

        for attempt in range(1, self.max_retries + 1):
            try:
                page_resp = self.session.get(CAS_LOGIN_URL, timeout=self.timeout)
            except requests.RequestException as exc:
                log.error("Error requesting login page: %s", exc)
                time.sleep(min(1.5 * attempt, 5))
                continue

            if not self._parse_login_page(page_resp.text, form):
                # Not on the login page — maybe already authenticated
                if "authserver/login" not in (page_resp.url or ""):
                    if self.validate_session():
                        self.is_logged_in = True
                        log.info("Existing authenticated session detected.")
                        break
                    self._clear_sso_cookies()
                log.error("Failed to parse login page tokens.")
                time.sleep(min(1.5 * attempt, 5))
                continue

            need_captcha = self._check_need_captcha(self.username)  # type: ignore[arg-type]
            log.info("Login attempt %d/%d", attempt, self.max_retries)
            if self._submit_login(form, need_captcha=need_captcha):
                break
            time.sleep(min(1.5 * attempt, 5))

        if self.is_logged_in and self.session_state_path:
            self.save_session_state()
        elif not self.is_logged_in:
            log.warning("Login failed after %d attempts.", self.max_retries)
        return self.is_logged_in

    # ------------------------------------------------------------------
    # Session validation
    # ------------------------------------------------------------------

    def validate_session(self) -> bool:
        try:
            resp = self.session.get(EAMS_STUDENT_INFO_URL, timeout=self.timeout)
        except requests.RequestException as exc:
            log.warning("Session check network error: %s", exc)
            self.is_logged_in = False
            return False

        if resp.status_code != 200 or "登录" in resp.text:
            self.is_logged_in = False
            return False
        if "姓名" in resp.text and "性别" in resp.text:
            self.is_logged_in = True
            return True
        if "过快点击" in resp.text:
            return True

        self.is_logged_in = False
        log.warning("Session validation: unexpected response.")
        return False

    # ------------------------------------------------------------------
    # High-level helpers
    # ------------------------------------------------------------------

    def restore_or_login(
        self,
        username: str | None = None,
        password: str | None = None,
        *,
        force_relogin: bool = False,
    ) -> bool:
        if username is not None:
            self.username = username
        if password is not None:
            self.password = password

        if (
            not force_relogin
            and self.session_state_path
            and self.session_state_path.exists()
        ):
            try:
                if self.load_session_state():
                    self._try_load_credentials()
                    log.info("Restored valid session from persisted state.")
                    return True
            except Exception as exc:
                log.warning("Failed to restore session state: %s", exc)

        return self.login()

    def ensure_logged_in(self, *, force_relogin: bool = False) -> bool:
        if not force_relogin and self.is_logged_in and self.validate_session():
            return True
        log.warning("Session expired, re-logging in…")
        return self.login()

    def get_student_info(self) -> dict[str, str] | None:
        html = self._fetch_student_info_html()
        if not html:
            return None
        text = bs4.BeautifulSoup(html, "lxml").text
        info = {
            "student_name": _extract(text, r"姓名：\s*([^\n]+)") or "未知",
            "gender": _extract(text, r"性别：\s*([^\n]+)"),
            "grade": _extract(text, r"年级：\s*([^\n]+)") or "未知",
            "major": _extract(text, r"专业：\s*([^\n]+)") or "未知",
            "college": _extract(text, r"院系：\s*([^\n]+)") or "未知",
            "student_id": _extract(text, r"学号：\s*([^\n]+)") or "未知",
        }
        if info["student_name"] == "未知" and info["student_id"] == "未知":
            log.warning("Student info page loaded but fields not parseable.")
            return None
        return info

    def close(self) -> None:
        self.is_logged_in = False
        self.session.close()

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def load_credentials_from_env(self, **kwargs: str) -> tuple[str, str]:
        """Load credentials from ``SKD_USERNAME`` / ``SKD_PASSWORD`` env vars."""
        self.username, self.password = load_credentials_from_env(**kwargs)
        return self.username, self.password

    def _ensure_credentials(self) -> None:
        if self.username and self.password:
            return
        if self.credential_path:
            self.load_credentials_from_file()
            return
        from .accounts import get_account, is_configured

        profile = os.environ.get("SKD_IDS_PROFILE")
        if profile or is_configured("ids"):
            account = get_account("ids", profile or "default")
            self.username, self.password = account.username, account.password
            return
        # Legacy environment variables remain a fallback for existing clients.
        try:
            self.load_credentials_from_env()
            return
        except ValueError:
            pass
        raise ValueError(
            "No credentials available. Provide username/password, "
            "credential_path, a local IDS profile, or SKD_USERNAME/SKD_PASSWORD env vars."
        )

    def _try_load_credentials(self) -> None:
        if (not self.username or not self.password) and self.credential_path:
            try:
                self.load_credentials_from_file()
            except Exception:
                pass

    @staticmethod
    def _new_login_form() -> dict[str, str]:
        return {
            "username": "",
            "password": "",
            "captcha": "",
            "_eventId": "submit",
            "cllt": "userNameLogin",
            "dllt": "generalLogin",
            "lt": "",
            "execution": "",
        }

    def _parse_login_page(self, html: str, form: dict[str, str]) -> bool:
        soup = bs4.BeautifulSoup(html, "lxml")
        salt_el = soup.select_one("#pwdEncryptSalt")
        exec_el = soup.select_one("#execution")
        if not salt_el or not exec_el:
            return False
        salt = salt_el.get("value", "")
        execution = exec_el.get("value", "")
        if not salt or not execution:
            return False
        form["_salt"] = salt  # stash for _submit_login
        form["execution"] = execution
        return True

    def _submit_login(
        self, form: dict[str, str], *, need_captcha: bool = False
    ) -> bool:
        salt = form.pop("_salt", "")
        form["username"] = self.username or ""
        form["password"] = encrypt_password(self.password or "", salt)

        attempts = self.captcha_max_retries if need_captcha else 1
        for captcha_try in range(1, attempts + 1):
            if need_captcha:
                if self.captcha_solver is None:
                    raise RuntimeError(
                        "Captcha required but no captcha_solver configured. "
                        "Pass captcha_solver= to SKDLoginClient or install "
                        "skd-login[captcha] and use default_ddddocr_solver()."
                    )
                try:
                    image = fetch_captcha_image(
                        self.session, timeout=self.timeout
                    )
                    form["captcha"] = self.captcha_solver(image)
                    log.info(
                        "Captcha try %d/%d: solver returned %r",
                        captcha_try, attempts, form["captcha"],
                    )
                except Exception as exc:
                    log.error("Captcha fetch/solve failed: %s", exc)
                    return False

            try:
                resp = self.session.post(
                    CAS_LOGIN_URL, data=form, timeout=self.timeout
                )
            except requests.RequestException as exc:
                log.error("Login request failed: %s", exc)
                self.is_logged_in = False
                return False

            self.session.cookies.update(resp.cookies)

            if resp.status_code != 200:
                if need_captcha and "验证码" in (resp.text or ""):
                    log.warning(
                        "Captcha rejected on try %d/%d, retrying.",
                        captcha_try, attempts,
                    )
                    continue
                log.error("Login failed (HTTP %d).", resp.status_code)
                self._warn_wrong_password(resp.text)
                self.is_logged_in = False
                return False

            self.is_logged_in = self.validate_session()
            if self.is_logged_in:
                log.info("Login successful.")
                return True

            if need_captcha and "验证码" in (resp.text or ""):
                log.warning(
                    "Captcha rejected on try %d/%d, retrying.",
                    captcha_try, attempts,
                )
                continue

            log.error("Login submitted but session still invalid.")
            self._warn_wrong_password(resp.text)
            return False

        log.error("Captcha exhausted %d attempts without success.", attempts)
        return False

    def _check_need_captcha(self, username: str) -> bool:
        try:
            resp = self.session.get(
                CAS_CAPTCHA_CHECK_URL,
                params={"username": username, "_": int(time.time() * 1000)},
                timeout=self.timeout,
            )
            return bool(resp.json().get("isNeed"))
        except Exception as exc:
            log.warning("Captcha check error: %s", exc)
            return False

    def _clear_sso_cookies(self) -> None:
        for cookie in list(self.session.cookies):
            domain = (cookie.domain or "").lower()
            if any(d in domain for d in SSO_COOKIE_DOMAINS):
                self.session.cookies.clear(
                    domain=cookie.domain,
                    path=cookie.path,
                    name=cookie.name,
                )

    def _fetch_student_info_html(self) -> str | None:
        try:
            resp = self.session.get(EAMS_STUDENT_INFO_URL, timeout=self.timeout)
        except requests.RequestException as exc:
            log.warning("Failed to access student info: %s", exc)
            return None
        if resp.status_code != 200 or "登录" in resp.text:
            log.warning("Student info unavailable (HTTP %d).", resp.status_code)
            return None
        return resp.text

    @staticmethod
    def _warn_wrong_password(text: str) -> None:
        if "您提供的用户名或者密码有误" in (text or ""):
            log.error("您提供的用户名或者密码有误")


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------

def _extract(text: str, pattern: str) -> str | None:
    m = re.search(pattern, text)
    return m.group(1).strip() if m else None


# ------------------------------------------------------------------
# Credential validation
# ------------------------------------------------------------------

CredentialStatus = Literal[
    "valid",            # login succeeded
    "invalid",          # CAS rejected the credentials
    "captcha_required", # CAS demands a captcha for this account
    "locked",           # the account is locked / too many failed attempts
    "network_error",    # transient network issue — retry later
    "error",            # other / unexpected failure
]


@dataclass(frozen=True)
class CredentialCheckResult:
    """Structured result of a single credential check."""

    username: str
    status: CredentialStatus
    detail: str | None = None

    @property
    def is_valid(self) -> bool:
        return self.status == "valid"


def check_credentials(
    username: str,
    password: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    captcha_solver: CaptchaSolver | None = None,
    captcha_max_retries: int = 3,
) -> CredentialCheckResult:
    """Probe a single (username, password) pair and report the outcome.

    Performs one CAS login attempt against a fresh session and inspects
    the response to distinguish between *invalid*, *captcha_required*,
    *locked*, *network_error*, and *valid*.  No state persists after
    the call — the temporary session is closed before returning.

    If CAS demands a captcha and ``captcha_solver`` is provided, the
    solver is invoked (up to ``captcha_max_retries`` times) and the
    final outcome is reported as for any other login.  When ``captcha_solver``
    is ``None``, the result is :data:`captcha_required` and the caller
    can decide whether to prompt the user, configure a solver, etc.
    """
    if not username or not password:
        return CredentialCheckResult(
            username=username,
            status="invalid",
            detail="empty username or password",
        )

    session = requests.Session()
    session.headers.update(DESKTOP_HEADERS)
    try:
        try:
            page = session.get(CAS_LOGIN_URL, timeout=timeout)
        except requests.RequestException as exc:
            return CredentialCheckResult(username, "network_error", str(exc))

        soup = bs4.BeautifulSoup(page.text, "lxml")
        salt_el = soup.select_one("#pwdEncryptSalt")
        exec_el = soup.select_one("#execution")
        if not salt_el or not exec_el:
            return CredentialCheckResult(
                username, "error", "cannot parse CAS login page"
            )
        salt = salt_el.get("value", "")
        execution = exec_el.get("value", "")
        if not salt or not execution:
            return CredentialCheckResult(
                username, "error", "missing salt/execution tokens"
            )

        # Captcha probe (best-effort; ignore transient failures)
        need_captcha = False
        try:
            cap = session.get(
                CAS_CAPTCHA_CHECK_URL,
                params={"username": username, "_": int(time.time() * 1000)},
                timeout=timeout,
            )
            need_captcha = bool(cap.json().get("isNeed"))
        except (requests.RequestException, ValueError):
            pass

        if need_captcha and captcha_solver is None:
            return CredentialCheckResult(
                username,
                "captcha_required",
                "CAS demands a captcha for this account",
            )

        encrypted = encrypt_password(password, salt)
        attempts = captcha_max_retries if need_captcha else 1
        last_text = ""
        last_status = 0
        for try_i in range(1, attempts + 1):
            form = {
                "username": username,
                "password": encrypted,
                "captcha": "",
                "_eventId": "submit",
                "cllt": "userNameLogin",
                "dllt": "generalLogin",
                "lt": "",
                "execution": execution,
            }
            if need_captcha:
                try:
                    image = fetch_captcha_image(session, timeout=timeout)
                    form["captcha"] = captcha_solver(image)  # type: ignore[misc]
                except requests.RequestException as exc:
                    return CredentialCheckResult(
                        username, "network_error", str(exc)
                    )
                except Exception as exc:
                    return CredentialCheckResult(
                        username, "error", f"captcha solver failed: {exc}"
                    )

            try:
                resp = session.post(
                    CAS_LOGIN_URL, data=form, timeout=timeout
                )
            except requests.RequestException as exc:
                return CredentialCheckResult(username, "network_error", str(exc))

            last_status = resp.status_code
            last_text = resp.text or ""

            if "您提供的用户名或者密码有误" in last_text:
                return CredentialCheckResult(
                    username, "invalid", "wrong username or password"
                )
            if "锁定" in last_text or "登录失败次数过多" in last_text:
                return CredentialCheckResult(
                    username, "locked", "account locked by CAS"
                )
            captcha_rejected = need_captcha and "验证码" in last_text
            if captcha_rejected:
                if try_i < attempts:
                    # solver gave wrong text; retry with a new image
                    continue
                return CredentialCheckResult(
                    username, "error",
                    f"captcha solver could not get past challenge in "
                    f"{captcha_max_retries} tries",
                )
            if last_status == 200:
                # Verify by hitting a protected page
                try:
                    check = session.get(
                        EAMS_STUDENT_INFO_URL, timeout=timeout
                    )
                except requests.RequestException as exc:
                    return CredentialCheckResult(
                        username, "network_error", str(exc)
                    )
                if check.status_code == 200 and "登录" not in check.text:
                    return CredentialCheckResult(username, "valid")
                return CredentialCheckResult(
                    username, "error", "session not established after login"
                )
            # Other non-200 status without captcha rejection
            break

        return CredentialCheckResult(
            username, "error", f"unexpected http {last_status}"
        )
    finally:
        session.close()


def validate_credentials(
    username: str,
    password: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    captcha_solver: CaptchaSolver | None = None,
) -> bool:
    """Convenience wrapper: ``True`` iff ``check_credentials`` returns valid."""
    return check_credentials(
        username, password,
        timeout=timeout,
        captcha_solver=captcha_solver,
    ).is_valid


def validate_credentials_batch(
    pairs: Iterable[tuple[str, str]],
    *,
    delay_seconds: float = 3.0,
    timeout: float = DEFAULT_TIMEOUT,
    on_result: Callable[[CredentialCheckResult], None] | None = None,
    stop_on_captcha: bool = True,
    captcha_solver: CaptchaSolver | None = None,
    captcha_max_retries: int = 3,
) -> list[CredentialCheckResult]:
    """Sequentially validate ``(username, password)`` pairs with a delay.

    Designed for credential **health checks** — periodically verifying
    that credentials your users have entrusted to your application are
    still valid (e.g. so you can prompt re-auth when a password has
    been changed at the IdP).  This is **not** a credential-stuffing
    primitive.

    Sequential by design.  No concurrent variant is shipped because
    parallel auth attempts against CAS look identical to abuse on the
    server side and will trigger lockouts on the real accounts you are
    trying to verify.

    :param pairs: iterable of ``(username, password)`` tuples
    :param delay_seconds: seconds to sleep **between** checks (default 3.0).
        Set to 0 only when you accept the rate-limit risk.
    :param timeout: per-request HTTP timeout
    :param on_result: optional callback fired for each result as it
        completes — useful for streaming progress.
    :param stop_on_captcha: when True (default), abort the entire batch
        on the first ``captcha_required`` result.  CAS demanding a
        captcha usually means it considers your traffic suspicious;
        continuing risks locking real accounts.
    """
    results: list[CredentialCheckResult] = []
    pair_list = list(pairs)
    for i, (u, p) in enumerate(pair_list):
        if i > 0 and delay_seconds > 0:
            time.sleep(delay_seconds)
        result = check_credentials(
            u, p,
            timeout=timeout,
            captcha_solver=captcha_solver,
            captcha_max_retries=captcha_max_retries,
        )
        results.append(result)
        if on_result is not None:
            try:
                on_result(result)
            except Exception:
                log.exception("on_result callback raised")
        if stop_on_captcha and result.status == "captcha_required":
            log.warning(
                "CAS demanded captcha for %s; aborting batch (%d/%d done) "
                "to avoid further lockouts. Pause and investigate.",
                u, i + 1, len(pair_list),
            )
            break
    return results
