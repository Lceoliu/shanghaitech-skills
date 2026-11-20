"""Tests for legacy egate helpers."""

from __future__ import annotations

import pytest
from requests.cookies import RequestsCookieJar, create_cookie

from skd_login import SKDLoginClient
from skd_login_components.legacy_egate import (
    bootstrap_legacy_egate_session,
    build_legacy_egate_mobile_headers,
    fetch_legacy_egate_lecture_count,
    get_legacy_egate_cookie_state,
    parse_legacy_egate_lecture_count_payload,
)
from skd_login_components._constants import (
    LEGACY_EGATE_ACTIVITY_HOME_URL,
    LEGACY_EGATE_AUTH_URL,
)

pytestmark = pytest.mark.extras


def test_cookie_state_reads_expected_subset(client: SKDLoginClient) -> None:
    jar = client.session.cookies
    jar.set_cookie(
        create_cookie(
            name="MOD_AUTH_CAS",
            value="mod-auth-ticket",
            domain="egate.shanghaitech.edu.cn",
            path="/",
        )
    )
    jar.set_cookie(
        create_cookie(
            name="_WEU",
            value="weu-token",
            domain="egate.shanghaitech.edu.cn",
            path="/xsfw/",
        )
    )
    jar.set_cookie(
        create_cookie(
            name="route",
            value="auth-route",
            domain="egate.shanghaitech.edu.cn",
            path="/authserver",
        )
    )
    jar.set_cookie(
        create_cookie(
            name="route",
            value="service-route",
            domain="egate.shanghaitech.edu.cn",
            path="/xsfw//sys/xshdapp/MobileXshdController",
        )
    )

    state = get_legacy_egate_cookie_state(client)
    assert state.authenticated is True
    assert state.mod_auth_cas == "mod-auth-ticket"
    assert state.weu == "weu-token"
    assert state.authserver_route == "auth-route"
    assert state.service_route == "service-route"


def test_bootstrap_exchanges_service_ticket(client: SKDLoginClient) -> None:
    client.ensure_logged_in = lambda *, force_relogin=False: True  # type: ignore[method-assign]

    class FakeResponse:
        def __init__(
            self, *, status_code: int, url: str, location: str | None = None
        ) -> None:
            self.status_code = status_code
            self.url = url
            self.text = ""
            self.cookies = RequestsCookieJar()
            self.headers: dict[str, str] = {}
            if location is not None:
                self.headers["Location"] = location

    def fake_get(url: str, *, allow_redirects: bool, timeout: float):
        assert allow_redirects is False
        if "ticket=ST-ticket" in url:
            client.session.cookies.set_cookie(
                create_cookie(
                    name="MOD_AUTH_CAS",
                    value="mod-auth-ticket",
                    domain="egate.shanghaitech.edu.cn",
                    path="/",
                )
            )
            client.session.cookies.set_cookie(
                create_cookie(
                    name="route",
                    value="auth-route",
                    domain="egate.shanghaitech.edu.cn",
                    path="/authserver",
                )
            )
            return FakeResponse(
                status_code=302,
                url=url,
                location="https://egate.shanghaitech.edu.cn/xsfw/sys/ydxshdxs/index.html",
            )
        if url.startswith(LEGACY_EGATE_AUTH_URL):
            return FakeResponse(
                status_code=302,
                url=url,
                location=(
                    "https://ids.shanghaitech.edu.cn/authserver/login"
                    "?service=https%3A%2F%2Fegate.shanghaitech.edu.cn"
                    "%2Fauthserver%2Flogin%3Fservice%3Dhttps%253A%252F"
                    "%252Fegate.shanghaitech.edu.cn%252Fxsfw%252Fsys"
                    "%252Fydxshdxs%252Findex.html"
                ),
            )
        if "ids.shanghaitech.edu.cn/authserver/login" in url:
            return FakeResponse(
                status_code=302,
                url=url,
                location=(
                    "https://egate.shanghaitech.edu.cn/authserver/login"
                    "?service=https%3A%2F%2Fegate.shanghaitech.edu.cn"
                    "%2Fxsfw%2Fsys%2Fydxshdxs%2Findex.html"
                    "&ticket=ST-ticket"
                ),
            )
        raise AssertionError(f"Unexpected URL: {url}")

    client.session.get = fake_get  # type: ignore[method-assign]

    state = bootstrap_legacy_egate_session(client)
    assert state.authenticated is True
    assert state.mod_auth_cas == "mod-auth-ticket"


def test_build_mobile_headers_default_referer() -> None:
    headers = build_legacy_egate_mobile_headers()
    assert headers["Referer"] == LEGACY_EGATE_ACTIVITY_HOME_URL
    assert "cpdaily" in headers["User-Agent"]
    assert headers["sec-ch-ua-mobile"] == "?1"


def test_build_mobile_headers_custom_referer() -> None:
    custom = "https://example.com/page"
    headers = build_legacy_egate_mobile_headers(referer=custom)
    assert headers["Referer"] == custom


def test_parse_lecture_count_payload() -> None:
    result = parse_legacy_egate_lecture_count_payload(
        {
            "returnCode": "#E000000000000",
            "description": "成功",
            "data": [
                {"BT": "当前学期完成形策讲座次数1，累计完成次数23"}
            ],
        }
    )
    assert result.current_semester_count == 1
    assert result.cumulative_count == 23


def test_fetch_lecture_count_parses_response(client: SKDLoginClient) -> None:
    class FakeResponse:
        def json(self):
            return {
                "returnCode": "#E000000000000",
                "description": "成功",
                "data": [
                    {"BT": "当前学期完成形策讲座次数2，累计完成次数24"}
                ],
            }

    import skd_login_components.legacy_egate as _mod

    original = _mod.request_legacy_egate

    def fake_request(_client, method, url, *, ensure_session, headers, data):
        assert method == "POST"
        assert "dqnxxqgrhz.do" in url
        return FakeResponse()

    _mod.request_legacy_egate = fake_request  # type: ignore[assignment]
    try:
        result = fetch_legacy_egate_lecture_count(client)
    finally:
        _mod.request_legacy_egate = original  # type: ignore[assignment]

    assert result.current_semester_count == 2
    assert result.cumulative_count == 24
