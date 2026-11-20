"""egate-new portal and service-hall helpers.

This module is the generic layer above :class:`SKDLoginClient`: it knows
how to talk to the egate-new portal shell, list service items, search local
catalog data, and build ``simJump`` launch URLs.  Specific services such as
``jbxxapp`` and ``jjrlfxapp`` should still live in their own modules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import requests

from ._constants import (
    DEFAULT_TIMEOUT,
    EGATE_NEW_BASE,
    PORTAL_INDEX_URL,
    PORTAL_SERVICE_CATALOG_CARD_ID,
    PORTAL_SERVICE_CATALOG_CARD_WID,
)
from ._xsfw import build_simjump_url

if TYPE_CHECKING:
    from skd_login.core import SKDLoginClient, ThreadSafeClient

ClientLike = "SKDLoginClient | ThreadSafeClient"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PortalFilterOption:
    """One selectable filter option from the service hall."""

    wid: str
    name: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PortalFilterGroup:
    """A service-hall filter group, e.g. category, department, or scene."""

    alias: str
    property_wid: str
    property_name: str
    options: tuple[PortalFilterOption, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "PortalFilterGroup":
        property_wid = str(row.get("propertyWid") or "")
        property_name = str(row.get("propertyName") or "")
        options = []
        for item in row.get("data") or []:
            if not isinstance(item, dict):
                continue
            wid = item.get(property_wid) if property_wid else None
            name = item.get(property_name) if property_name else None
            options.append(
                PortalFilterOption(
                    wid=str(wid or ""),
                    name=str(name or ""),
                    raw=item,
                )
            )
        return cls(
            alias=str(row.get("alias") or ""),
            property_wid=property_wid,
            property_name=property_name,
            options=tuple(options),
            raw=row,
        )


@dataclass(frozen=True)
class PortalServiceItem:
    """One service item from egate-new's service hall."""

    wid: str
    name: str
    pinyin: str | None
    category: str | None
    department: str | None
    service_ids: tuple[str, ...]
    online_service_type: int | None
    service_type: int | None
    enabled: bool | None
    authorized: bool | None
    work_guide: bool
    visit_count: int | None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "PortalServiceItem":
        return cls(
            wid=str(row.get("itemWid") or row.get("wid") or ""),
            name=str(row.get("itemName") or row.get("name") or ""),
            pinyin=_non_empty(row.get("itemPinYin")),
            category=_non_empty(row.get("itemCategory")),
            department=_non_empty(row.get("itemDept")),
            service_ids=tuple(str(v) for v in (row.get("serviceList") or [])),
            online_service_type=_int_or_none(row.get("onlineServiceType")),
            service_type=_int_or_none(row.get("serviceType")),
            enabled=_bool_or_none(row.get("isEnabled")),
            authorized=_bool_or_none(row.get("isAuthorized")),
            work_guide=bool(row.get("workGuide")),
            visit_count=_int_or_none(row.get("visitCount")),
            raw=row,
        )

    def launch_url(
        self,
        *,
        is_online: str | int | None = None,
        lang_country: str = "zh_CN",
        page_code: str = "hall",
    ) -> str:
        """Build the egate-new ``simJump`` URL for this service item."""
        return build_portal_service_launch_url(
            self,
            is_online=self.online_service_type if is_online is None else is_online,
            lang_country=lang_country,
            page_code=page_code,
        )


@dataclass(frozen=True)
class PortalServiceCatalog:
    """Flattened service-hall catalog plus raw server payload."""

    services: tuple[PortalServiceItem, ...]
    filters: tuple[PortalFilterGroup, ...] = ()
    total: int | None = None
    user_id: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "PortalServiceCatalog":
        data = payload.get("data") or {}
        services: list[PortalServiceItem] = []
        for group in data.get("serviceItemList") or []:
            if not isinstance(group, dict):
                continue
            for row in group.get("datas") or []:
                if isinstance(row, dict):
                    services.append(PortalServiceItem.from_row(row))

        filters = tuple(
            PortalFilterGroup.from_row(row)
            for row in data.get("filterItem") or []
            if isinstance(row, dict)
        )
        return cls(
            services=tuple(services),
            filters=filters,
            total=_int_or_none(data.get("total")),
            user_id=_non_empty(data.get("userId")),
            raw=payload,
        )

    def search(
        self,
        query: str,
        *,
        category: str | None = None,
        department: str | None = None,
    ) -> tuple[PortalServiceItem, ...]:
        """Return catalog services whose name/pinyin/category/dept match."""
        q = query.strip().casefold()
        category_q = category.strip().casefold() if category else None
        department_q = department.strip().casefold() if department else None
        matched = []
        for item in self.services:
            haystack = " ".join(
                part or ""
                for part in (
                    item.name,
                    item.pinyin,
                    item.category,
                    item.department,
                )
            ).casefold()
            if q and q not in haystack:
                continue
            if category_q and category_q not in (item.category or "").casefold():
                continue
            if (
                department_q
                and department_q not in (item.department or "").casefold()
            ):
                continue
            matched.append(item)
        return tuple(matched)

    def get_by_wid(self, wid: str) -> PortalServiceItem | None:
        """Return the first service with the given item WID."""
        for item in self.services:
            if item.wid == wid:
                return item
        return None


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def portal_json_headers(*, referer: str = PORTAL_INDEX_URL) -> dict[str, str]:
    """Headers used by egate-new portal JSON endpoints."""
    return {
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "Origin": EGATE_NEW_BASE,
        "Referer": referer,
        "X-Requested-With": "XMLHttpRequest",
    }


def request_portal_json(
    client: ClientLike | None,
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_data: dict[str, Any] | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Send a portal JSON request with an optional authenticated client."""
    session, owned, request_timeout = _get_session(client, timeout)
    url = path if path.startswith("http") else f"{EGATE_NEW_BASE}{path}"
    try:
        resp = session.request(
            method.upper(),
            url,
            params=params,
            json=json_data,
            headers=portal_json_headers(),
            timeout=request_timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
    finally:
        if owned:
            session.close()
    if not isinstance(payload, dict):
        raise RuntimeError(f"Portal endpoint returned non-object JSON: {url}")
    return payload


def fetch_portal_service_catalog(
    client: ClientLike | None = None,
    *,
    page_number: int = 1,
    page_size: int = 10,
    lang: str = "zh_CN",
    card_wid: str = PORTAL_SERVICE_CATALOG_CARD_WID,
    card_id: str = PORTAL_SERVICE_CATALOG_CARD_ID,
) -> PortalServiceCatalog:
    """Fetch the public service-hall catalog and return flattened services."""
    payload = request_portal_json(
        client,
        "POST",
        f"/execCardMethod/{card_wid}/{card_id}",
        json_data={
            "cardId": card_id,
            "cardWid": card_wid,
            "method": "renderData",
            "param": {
                "pageNumber": page_number,
                "pageSize": page_size,
                "lang": lang,
            },
        },
    )
    return PortalServiceCatalog.from_payload(payload)


def fetch_portal_service_detail(
    client: ClientLike | None,
    service_id: str,
    *,
    filter_key: int = 0,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fetch raw detail for a portal service item by item WID."""
    query = {"serviceId": service_id, "filterKey": filter_key}
    if params:
        query["params"] = params
    return request_portal_json(
        client,
        "GET",
        f"/queryServiceByWid/{service_id}/{filter_key}",
        params=query,
    )


def fetch_portal_login_user(client: ClientLike | None) -> dict[str, Any]:
    """Return raw portal login-user JSON; ``data`` is null for guests."""
    return request_portal_json(client, "GET", "/getLoginUser")


def fetch_portal_permission_routes(
    client: ClientLike | None,
    *,
    lang_country: str = "zh_CN",
) -> dict[str, Any]:
    """Return raw portal site/theme routes available to the current user."""
    return request_portal_json(
        client,
        "GET",
        "/getUserPermissionRouters",
        params={"langCountry": lang_country},
    )


def build_portal_service_launch_url(
    service: PortalServiceItem | dict[str, Any] | str,
    name: str | None = None,
    *,
    is_online: str | int | None = 0,
    lang_country: str = "zh_CN",
    page_code: str = "hall",
) -> str:
    """Build a generic ``simJump`` launch URL for a portal service item."""
    if isinstance(service, PortalServiceItem):
        wid = service.wid
        item_name = service.name
        online = service.online_service_type if is_online is None else is_online
    elif isinstance(service, dict):
        wid = str(service.get("itemWid") or service.get("wid") or "")
        item_name = str(service.get("itemName") or service.get("name") or "")
        online = (
            service.get("onlineServiceType") if is_online is None else is_online
        )
    else:
        wid = service
        item_name = name or ""
        online = is_online

    if not wid or not item_name:
        raise ValueError("service wid and name are required")
    return build_simjump_url(
        wid,
        item_name,
        is_online=0 if online is None else online,
        lang_country=lang_country,
        page_code=page_code,
    )


# ---------------------------------------------------------------------------
# Internal
# ---------------------------------------------------------------------------

def _get_session(
    client: ClientLike | None,
    timeout: float | None,
) -> tuple[requests.Session, bool, float]:
    if client is None:
        return requests.Session(), True, timeout or DEFAULT_TIMEOUT
    return client.session, False, timeout or getattr(client, "timeout", DEFAULT_TIMEOUT)


def _non_empty(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _bool_or_none(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes"}:
        return True
    if text in {"0", "false", "no"}:
        return False
    return None
