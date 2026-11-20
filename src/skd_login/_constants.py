"""Centralized URLs, headers, and default parameters."""

from __future__ import annotations

# ---------------------------------------------------------------------------
# CAS / EAMS
# ---------------------------------------------------------------------------

CAS_LOGIN_URL = (
    "https://ids.shanghaitech.edu.cn/authserver/login"
    "?service=https%3A%2F%2Fegate-new.shanghaitech.edu.cn%2Flogin"
)

CAS_CAPTCHA_CHECK_URL = (
    "https://ids.shanghaitech.edu.cn/authserver/checkNeedCaptcha.htl"
)

CAS_CAPTCHA_IMAGE_URL = (
    "https://ids.shanghaitech.edu.cn/authserver/getCaptcha.htl"
)

EAMS_STUDENT_INFO_URL = (
    "https://eams.shanghaitech.edu.cn/eams/stdDetail.action"
)

# Domains whose cookies should be cleared on SSO reset
SSO_COOKIE_DOMAINS = (
    "ids.shanghaitech.edu.cn",
    "egate-new.shanghaitech.edu.cn",
)

# ---------------------------------------------------------------------------
# Default HTTP headers
# ---------------------------------------------------------------------------

DESKTOP_HEADERS: dict[str, str] = {
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8,"
        "application/signed-exchange;v=b3;q=0.7"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,en-GB;q=0.7,en-US;q=0.6",
    "Cache-Control": "max-age=0",
    "Connection": "keep-alive",
    "Content-Type": "application/x-www-form-urlencoded",
    "Origin": "null",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36 Edg/134.0.0.0"
    ),
    "sec-ch-ua": (
        '"Chromium";v="134", "Not:A-Brand";v="24", '
        '"Microsoft Edge";v="134"'
    ),
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

DEFAULT_TIMEOUT: float = 10.0
DEFAULT_MAX_RETRIES: int = 3
DEFAULT_RELOGIN_COOLDOWN: float = 3.0
