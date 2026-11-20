"""Constants for optional ShanghaiTech campus components."""

from __future__ import annotations

DEFAULT_TIMEOUT: float = 10.0
DEFAULT_MAX_REDIRECTS: int = 8

# egate-new portal
EGATE_NEW_BASE = "https://egate-new.shanghaitech.edu.cn"
EGATE_NEW_SIM_JUMP_URL = f"{EGATE_NEW_BASE}/simJump"
EGATE_NEW_HOME_URL = f"{EGATE_NEW_BASE}/orange/index.html"
PORTAL_INDEX_URL = f"{EGATE_NEW_BASE}/purple/index.html"
PORTAL_SERVICE_CATALOG_CARD_WID = "15141726211612716"
PORTAL_SERVICE_CATALOG_CARD_ID = "CUS_CARD_ALLHALLSERVICEITEM"

# Legacy egate / xsfw
LEGACY_EGATE_HOST = "https://egate.shanghaitech.edu.cn"
LEGACY_EGATE_DOMAIN = "egate.shanghaitech.edu.cn"
LEGACY_EGATE_AUTH_URL = f"{LEGACY_EGATE_HOST}/authserver/login"
LEGACY_EGATE_ACTIVITY_HOME_URL = (
    f"{LEGACY_EGATE_HOST}/xsfw/sys/ydxshdxs/index.html"
)
LEGACY_EGATE_SCAN_URL = (
    f"{LEGACY_EGATE_HOST}/xsfw//sys/xshdapp"
    "/MobileXshdController/xsqd.do"
)
LEGACY_EGATE_ATTENDED_URL = (
    f"{LEGACY_EGATE_HOST}/xsfw//sys/xshdapp"
    "/MobileXshdController/wcygdhd.do"
)
LEGACY_EGATE_LECTURE_COUNT_URL = (
    f"{LEGACY_EGATE_HOST}/xsfw//sys/xshdapp"
    "/xshdApply/dqnxxqgrhz.do"
)

# Student profile (jbxxapp)
JBXXAPP_ITEM_WID = "914645417948372992"
JBXXAPP_ITEM_NAME = "学生基本信息"
JBXXAPP_BASE = f"{LEGACY_EGATE_HOST}/xsfw/sys/jbxxapp"
JBXXAPP_INIT_URL = f"{JBXXAPP_BASE}/modules/jbxx.do"
JBXXAPP_BASIC_INFO_URL = f"{JBXXAPP_BASE}/modules/jbxx/cxxsjbxx.do"
JBXXAPP_FAMILY_INFO_URL = f"{JBXXAPP_BASE}/modules/jbxx/txxsjtxx.do"
JBXXAPP_DXCJ_INIT_URL = f"{JBXXAPP_BASE}/modules/dxcj.do"
JBXXAPP_EDUCATION_HISTORY_URL = f"{JBXXAPP_BASE}/modules/dxcj/txxxjl.do"
JBXXAPP_SOCIAL_HISTORY_URL = f"{JBXXAPP_BASE}/modules/dxcj/txshjl.do"
JBXXAPP_EXAM_SCORES_URL = f"{JBXXAPP_BASE}/modules/dxcj/txkscj.do"

# emap component (file/photo retrieval)
EMAP_BASE = f"{LEGACY_EGATE_HOST}/xsfw/sys/emapcomponent"
EMAP_PHOTO_META_URL_TEMPLATE = (
    f"{EMAP_BASE}/file/getUploadedAttachment/{{photo_id}}.do"
)

# Holiday leave registration (jjrlfxapp)
JJRLFXAPP_ITEM_WID = "932446692524777472"
JJRLFXAPP_ITEM_NAME = "节假日离返校"
JJRLFXAPP_BASE = f"{LEGACY_EGATE_HOST}/xsfw/sys/jjrlfxapp"
JJRLFXAPP_INIT_URL = f"{JJRLFXAPP_BASE}/modules/register.do"
JJRLFXAPP_OPEN_HOLIDAYS_URL = (
    f"{JJRLFXAPP_BASE}/commoncall/callQuery/xsdjjjrxxcx-MINE-QUERY.do"
)
JJRLFXAPP_HISTORY_LIST_URL = (
    f"{JJRLFXAPP_BASE}/commoncall/callQuery/xsdjlssj-MINE-QUERY.do"
)
JJRLFXAPP_HISTORY_DETAIL_URL = (
    f"{JJRLFXAPP_BASE}/modules/register/xsdjlsjlbg.do"
)
JJRLFXAPP_SUBMIT_URL = f"{JJRLFXAPP_BASE}/modules/register/xsbgdjbd.do"

MOBILE_HEADERS: dict[str, str] = {
    "Host": LEGACY_EGATE_DOMAIN,
    "sec-ch-ua-platform": '"Android"',
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 16; RMX3706 "
        "Build/BP2A.250605.015; wv) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 "
        "Chrome/138.0.7204.179 Mobile Safari/537.36 "
        "cpdaily/9.5.7 wisedu/9.5.7"
    ),
    "Accept": "application/json, text/plain, */*",
    "sec-ch-ua": (
        '"Not)A;Brand";v="8", "Chromium";v="138", '
        '"Android WebView";v="138"'
    ),
    "sec-ch-ua-mobile": "?1",
    "Origin": LEGACY_EGATE_HOST,
    "X-Requested-With": "com.wisedu.cpdaily",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Dest": "empty",
    "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}
