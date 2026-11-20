"""Shared helpers for any /xsfw/sys/{appName}/ service.

Every WisEdu CASP-style xsfw app on egate-new follows the same launch
pattern: ``simJump`` on egate-new generates a ``gid_`` token and
redirects through CAS to ``index.do``, then a POST of ``*json=1`` to
``modules/{module}.do`` refreshes the per-app ``_WEU`` cookie.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import quote, urlencode

from ._constants import (
    EGATE_NEW_HOME_URL,
    EGATE_NEW_SIM_JUMP_URL,
    LEGACY_EGATE_HOST,
)

if TYPE_CHECKING:
    from skd_login.core import SKDLoginClient, ThreadSafeClient


def build_simjump_url(
    item_wid: str,
    item_name: str,
    *,
    is_online: str | int = 0,
    lang_country: str = "zh_CN",
    page_code: str = "hall",
) -> str:
    """Construct the egate-new ``simJump`` launch URL for a service item."""
    query = urlencode(
        {
            "id": item_wid,
            "name": item_name,
            "isOnline": str(is_online),
            "langCountry": lang_country,
            "pageCode": page_code,
        },
        quote_via=quote,
    )
    return f"{EGATE_NEW_SIM_JUMP_URL}?{query}"


def xhr_headers(referer: str, *, form: bool = False) -> dict[str, str]:
    """Standard XHR headers used by xsfw apps."""
    h = {
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "X-Requested-With": "XMLHttpRequest",
        "Origin": LEGACY_EGATE_HOST,
        "Referer": referer,
    }
    if form:
        h["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
    return h


def bootstrap_xsfw_app(
    client: "SKDLoginClient | ThreadSafeClient",
    *,
    item_wid: str,
    item_name: str,
    expected_app: str,
    init_url: str | None = None,
    force_relogin: bool = False,
) -> str:
    """Launch an xsfw app and return the landed ``index.do?gid_=...`` URL.

    ``expected_app`` is the path segment under ``/xsfw/sys/`` (e.g.
    ``"jbxxapp"``); the function raises if the simJump redirect chain
    does not land on that app.

    If ``init_url`` is given, the per-app ``*json=1`` refresh is POSTed
    after the redirect chain completes.  This is the bootstrap step that
    issues the new ``_WEU`` cookie required by data endpoints.
    """
    if not client.ensure_logged_in(force_relogin=force_relogin):
        raise RuntimeError("CAS login required for xsfw bootstrap.")

    # Warm egate-new portal so its session is alive
    client.session.get(
        EGATE_NEW_HOME_URL,
        timeout=client.timeout,
        allow_redirects=True,
    )

    resp = client.session.get(
        build_simjump_url(item_wid, item_name),
        headers={"Referer": EGATE_NEW_HOME_URL},
        timeout=client.timeout,
        allow_redirects=True,
    )
    if expected_app not in resp.url:
        raise RuntimeError(
            f"simJump did not land on /xsfw/sys/{expected_app}/; "
            f"final URL: {resp.url}"
        )
    final_url = resp.url

    if init_url:
        client.session.post(
            init_url,
            headers=xhr_headers(final_url, form=True),
            data="*json=1",
            timeout=client.timeout,
        )
    return final_url
