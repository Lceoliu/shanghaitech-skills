"""Legacy egate / xsfw service helpers built on top of an authenticated client."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urljoin

import requests

from ._constants import (
    DEFAULT_MAX_REDIRECTS,
    LEGACY_EGATE_ACTIVITY_HOME_URL,
    LEGACY_EGATE_ATTENDED_URL,
    LEGACY_EGATE_AUTH_URL,
    LEGACY_EGATE_DOMAIN,
    LEGACY_EGATE_LECTURE_COUNT_URL,
    LEGACY_EGATE_SCAN_URL,
    MOBILE_HEADERS,
)

if TYPE_CHECKING:
    from skd_login.core import SKDLoginClient, ThreadSafeClient


# ------------------------------------------------------------------
# Data classes
# ------------------------------------------------------------------

@dataclass(frozen=True)
class LegacyEgateCookieState:
    """Relevant cookie subset for legacy egate/xsfw access."""

    mod_auth_cas: str | None
    weu: str | None
    authserver_route: str | None
    service_route: str | None

    @property
    def authenticated(self) -> bool:
        return bool(self.mod_auth_cas)


@dataclass(frozen=True)
class LegacyEgateLectureCount:
    """Parsed lecture-count response from old egate."""

    summary_text: str
    current_semester_count: int | None
    cumulative_count: int | None
    payload: dict[str, Any]


# ------------------------------------------------------------------
# Headers
# ------------------------------------------------------------------

def build_legacy_egate_mobile_headers(
    *, referer: str = LEGACY_EGATE_ACTIVITY_HOME_URL,
) -> dict[str, str]:
    return {**MOBILE_HEADERS, "Referer": referer}


# ------------------------------------------------------------------
# Cookie introspection
# ------------------------------------------------------------------

def get_legacy_egate_cookie_state(
    client: SKDLoginClient | ThreadSafeClient,
) -> LegacyEgateCookieState:
    jar = client.session.cookies
    return LegacyEgateCookieState(
        mod_auth_cas=_find_cookie(jar, "MOD_AUTH_CAS"),
        weu=_find_cookie(jar, "_WEU", path_prefix="/xsfw/"),
        authserver_route=_find_cookie(jar, "route", path_prefix="/authserver"),
        service_route=_find_cookie(
            jar, "route", exclude_path_prefix="/authserver"
        ),
    )


# ------------------------------------------------------------------
# Session bootstrap
# ------------------------------------------------------------------

def bootstrap_legacy_egate_session(
    client: SKDLoginClient | ThreadSafeClient,
    *,
    service_url: str | None = None,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    force_relogin: bool = False,
) -> LegacyEgateCookieState:
    """Exchange a CAS service ticket for the legacy egate ``MOD_AUTH_CAS``."""
    if not client.ensure_logged_in(force_relogin=force_relogin):
        raise RuntimeError(
            "CAS/EAMS session is not available for legacy egate bootstrap."
        )

    state = get_legacy_egate_cookie_state(client)
    if state.authenticated and not force_relogin:
        return state

    url = _build_login_url(service_url)
    last: requests.Response | None = None
    for _ in range(max_redirects):
        try:
            last = client.session.get(
                url, allow_redirects=False, timeout=client.timeout
            )
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Legacy egate bootstrap request failed: {exc}"
            ) from exc

        client.session.cookies.update(last.cookies)
        state = get_legacy_egate_cookie_state(client)
        if state.authenticated:
            return state

        location = last.headers.get("Location")
        if not location:
            break
        url = urljoin(last.url, location)

    detail = ""
    if last is not None:
        detail = f" last_status={last.status_code} last_url={last.url}"
    raise RuntimeError(f"Failed to obtain legacy egate MOD_AUTH_CAS.{detail}")


# ------------------------------------------------------------------
# Requests
# ------------------------------------------------------------------

def request_legacy_egate(
    client: SKDLoginClient | ThreadSafeClient,
    method: str,
    url: str,
    *,
    service_url: str | None = None,
    ensure_session: bool = True,
    force_relogin: bool = False,
    **kwargs: Any,
) -> requests.Response:
    if ensure_session:
        bootstrap_legacy_egate_session(
            client,
            service_url=service_url or url,
            force_relogin=force_relogin,
        )
    kwargs.setdefault("timeout", client.timeout)
    resp = client.session.request(method.upper(), url, **kwargs)
    client.session.cookies.update(resp.cookies)
    return resp


def submit_legacy_egate_scan(
    client: SKDLoginClient | ThreadSafeClient,
    wid: str,
    *,
    headers: dict[str, str] | None = None,
) -> requests.Response:
    return request_legacy_egate(
        client,
        "POST",
        LEGACY_EGATE_SCAN_URL,
        ensure_session=True,
        headers=headers or build_legacy_egate_mobile_headers(),
        data={"WID": wid},
    )


def fetch_legacy_egate_attended_activities(
    client: SKDLoginClient | ThreadSafeClient,
    *,
    headers: dict[str, str] | None = None,
) -> requests.Response:
    return request_legacy_egate(
        client,
        "POST",
        LEGACY_EGATE_ATTENDED_URL,
        ensure_session=True,
        headers=headers or build_legacy_egate_mobile_headers(),
        data={},
    )


def fetch_legacy_egate_lecture_count(
    client: SKDLoginClient | ThreadSafeClient,
    *,
    headers: dict[str, str] | None = None,
) -> LegacyEgateLectureCount:
    resp = request_legacy_egate(
        client,
        "POST",
        LEGACY_EGATE_LECTURE_COUNT_URL,
        ensure_session=True,
        headers=headers or build_legacy_egate_mobile_headers(),
        data={},
    )
    try:
        payload = resp.json()
    except ValueError as exc:
        raise RuntimeError(
            "Legacy egate lecture-count response is not valid JSON."
        ) from exc
    return parse_legacy_egate_lecture_count_payload(payload)


# ------------------------------------------------------------------
# Parsing
# ------------------------------------------------------------------

def parse_legacy_egate_lecture_count_payload(
    payload: dict[str, Any],
) -> LegacyEgateLectureCount:
    entries = payload.get("data")
    if not isinstance(entries, list) or not entries:
        raise RuntimeError(
            "Legacy egate lecture-count response has no usable data."
        )

    first = entries[0]
    if not isinstance(first, dict):
        raise RuntimeError("Legacy egate lecture-count item is malformed.")

    summary = first.get("BT")
    if not isinstance(summary, str) or not summary.strip():
        raise RuntimeError("Legacy egate lecture-count missing BT summary.")

    summary = summary.strip()
    return LegacyEgateLectureCount(
        summary_text=summary,
        current_semester_count=_extract_int(
            summary, r"当前学期完成形策讲座次数\s*(\d+)"
        ),
        cumulative_count=_extract_int(summary, r"累计完成次数\s*(\d+)"),
        payload=payload,
    )


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------

def _build_login_url(service_url: str | None = None) -> str:
    target = (service_url or LEGACY_EGATE_ACTIVITY_HOME_URL).strip()
    if not target:
        raise ValueError("service_url must not be empty")
    return f"{LEGACY_EGATE_AUTH_URL}?service={quote(target, safe='')}"


def _find_cookie(
    jar: requests.cookies.RequestsCookieJar,
    name: str,
    *,
    path_prefix: str | None = None,
    exclude_path_prefix: str | None = None,
) -> str | None:
    matched: str | None = None
    for cookie in jar:
        if LEGACY_EGATE_DOMAIN not in (cookie.domain or "").lower():
            continue
        if cookie.name != name:
            continue
        path = cookie.path or "/"
        if path_prefix is not None and not path.startswith(path_prefix):
            continue
        if exclude_path_prefix is not None and path.startswith(
            exclude_path_prefix
        ):
            continue
        matched = cookie.value
    return matched


def _extract_int(text: str, pattern: str) -> int | None:
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None
