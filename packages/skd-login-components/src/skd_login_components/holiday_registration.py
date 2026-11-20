"""Holiday leave registration via the ``jjrlfxapp`` xsfw service.

This implements the 节假日离返校 (holiday leave-school registration) flow on
``egate.shanghaitech.edu.cn/xsfw/sys/jjrlfxapp/``.

Read paths (verified end-to-end):
    * :func:`fetch_open_holidays` — currently-open registration windows
    * :func:`fetch_registration_history` — past registrations with all fields

Write path (constructed from the model schema; only exercisable when a
holiday window is open):
    * :func:`submit_holiday_registration` — auto-fill and submit a new record
"""

from __future__ import annotations

import json as _json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from ._constants import (
    JJRLFXAPP_HISTORY_DETAIL_URL,
    JJRLFXAPP_HISTORY_LIST_URL,
    JJRLFXAPP_INIT_URL,
    JJRLFXAPP_ITEM_NAME,
    JJRLFXAPP_ITEM_WID,
    JJRLFXAPP_OPEN_HOLIDAYS_URL,
    JJRLFXAPP_SUBMIT_URL,
)
from ._xsfw import bootstrap_xsfw_app, xhr_headers

if TYPE_CHECKING:
    from skd_login.core import SKDLoginClient, ThreadSafeClient

ClientLike = "SKDLoginClient | ThreadSafeClient"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OpenHoliday:
    """A holiday currently open for registration."""

    code: str            # JJRDM
    name: str            # JJRMC
    academic_year: str   # DJXN
    raw: dict[str, Any]

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "OpenHoliday":
        return cls(
            code=row.get("JJRDM", ""),
            name=row.get("JJRMC", ""),
            academic_year=row.get("DJXN", ""),
            raw=row,
        )


@dataclass(frozen=True)
class HolidayRegistration:
    """A past or pending leave-registration record (``xsdjlsjlbg`` row)."""

    wid: str                                    # WID — primary key
    holiday_code: str                           # JJRDM
    holiday_name: str | None                    # JJRMC / JJRDM_DISPLAY
    academic_year: str | None                   # DJXN
    register_date: str | None                   # DJRQ
    leave_type: str | None                      # LXYYDM_DISPLAY (留校/离校)
    leave_reason: str | None                    # DZ_LXYY_DISPLAY
    leave_reason_detail: str | None             # DZ_XXLXYY
    leave_start_date: str | None                # DZ_LXKSRQ
    leave_end_date: str | None                  # DZ_LXJSRQ
    expected_return_date: str | None            # YJFXRQ
    destination_province: str | None            # YL5_DISPLAY
    destination_city: str | None                # YL6_DISPLAY
    destination_district: str | None            # YL7_DISPLAY
    destination_address: str | None             # YL4
    phone: str | None                           # SJH
    emergency_contact: str | None               # JJLXR
    emergency_phone: str | None                 # JJLXRDH
    note: str | None                            # BZ
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "HolidayRegistration":
        def s(key: str) -> str | None:
            v = row.get(key)
            return v if isinstance(v, str) and v else None

        return cls(
            wid=row.get("WID", ""),
            holiday_code=row.get("JJRDM", ""),
            holiday_name=s("JJRDM_DISPLAY") or s("JJRMC"),
            academic_year=s("DJXN"),
            register_date=s("DJRQ"),
            leave_type=s("LXYYDM_DISPLAY"),
            leave_reason=s("DZ_LXYY_DISPLAY"),
            leave_reason_detail=s("DZ_XXLXYY"),
            leave_start_date=s("DZ_LXKSRQ"),
            leave_end_date=s("DZ_LXJSRQ"),
            expected_return_date=s("YJFXRQ"),
            destination_province=s("YL5_DISPLAY"),
            destination_city=s("YL6_DISPLAY"),
            destination_district=s("YL7_DISPLAY"),
            destination_address=s("YL4"),
            phone=s("SJH"),
            emergency_contact=s("JJLXR"),
            emergency_phone=s("JJLXRDH"),
            note=s("BZ"),
            raw=row,
        )


# ---------------------------------------------------------------------------
# Session bootstrap
# ---------------------------------------------------------------------------

def bootstrap_jjrlfxapp_session(
    client: ClientLike,
    *,
    force_relogin: bool = False,
) -> str:
    """Launch jjrlfxapp; return the index.do URL with ``gid_``."""
    return bootstrap_xsfw_app(
        client,
        item_wid=JJRLFXAPP_ITEM_WID,
        item_name=JJRLFXAPP_ITEM_NAME,
        expected_app="jjrlfxapp",
        init_url=JJRLFXAPP_INIT_URL,
        force_relogin=force_relogin,
    )


# ---------------------------------------------------------------------------
# Read endpoints
# ---------------------------------------------------------------------------

def fetch_open_holidays(
    client: ClientLike,
    *,
    referer: str | None = None,
    ensure_session: bool = True,
) -> list[OpenHoliday]:
    """Return holidays currently open for leave registration (may be empty)."""
    referer = _ensure_referer(client, referer, ensure_session)

    resp = client.session.post(
        JJRLFXAPP_OPEN_HOLIDAYS_URL,
        headers=xhr_headers(referer, form=True),
        data={
            "requestParams": "{}",
            "actionType": "MINE",
            "actionName": "xsdjjjrxxcx",
            "dataModelAction": "QUERY",
        },
        timeout=client.timeout,
    )
    resp.raise_for_status()
    payload = resp.json()
    rows = payload.get("data", []) or []
    return [OpenHoliday.from_row(r) for r in rows]


def fetch_registration_history(
    client: ClientLike,
    *,
    page_number: int = 1,
    page_size: int = 10,
    referer: str | None = None,
    ensure_session: bool = True,
) -> list[HolidayRegistration]:
    """Return past leave registrations as :class:`HolidayRegistration` rows."""
    referer = _ensure_referer(client, referer, ensure_session)

    resp = client.session.post(
        JJRLFXAPP_HISTORY_DETAIL_URL,
        headers=xhr_headers(referer, form=True),
        data={"pageSize": str(page_size), "pageNumber": str(page_number)},
        timeout=client.timeout,
    )
    resp.raise_for_status()
    payload = resp.json()
    rows = (
        payload.get("datas", {})
        .get("xsdjlsjlbg", {})
        .get("rows", [])
    )
    return [HolidayRegistration.from_row(r) for r in rows]


def fetch_registration_history_short(
    client: ClientLike,
    *,
    referer: str | None = None,
    ensure_session: bool = True,
) -> list[dict[str, Any]]:
    """Lightweight history (just ``WID`` / ``DJRQ`` / ``JJRMC`` per record)."""
    referer = _ensure_referer(client, referer, ensure_session)

    resp = client.session.post(
        JJRLFXAPP_HISTORY_LIST_URL,
        headers=xhr_headers(referer, form=True),
        data={
            "requestParams": "{}",
            "actionType": "MINE",
            "actionName": "xsdjlssj",
            "dataModelAction": "QUERY",
        },
        timeout=client.timeout,
    )
    resp.raise_for_status()
    return resp.json().get("data", []) or []


# ---------------------------------------------------------------------------
# Write endpoint
# ---------------------------------------------------------------------------

LeaveType = Literal["leave", "stay"]   # 离校 / 留校


def build_registration_payload(
    *,
    holiday_code: str,
    academic_year: str,
    leave_type: LeaveType,
    phone: str,
    leave_start_date: str | None = None,
    leave_end_date: str | None = None,
    expected_return_date: str | None = None,
    leave_reason_code: str | None = None,
    leave_reason_detail: str | None = None,
    destination_province: str | None = None,
    destination_city: str | None = None,
    destination_district: str | None = None,
    destination_address: str | None = None,
    emergency_contact: str | None = None,
    emergency_phone: str | None = None,
    family_phone: str | None = None,
    email: str | None = None,
    note: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the form payload using the field names observed on the server.

    See module docstring for the field-to-meaning mapping.  Pass overrides
    or rarely-needed fields via ``extra``.
    """
    # LXYYDM: "0" for 离校 (leaving campus), "1" for 留校 (staying)
    lxyy_code = "0" if leave_type == "leave" else "1"
    payload: dict[str, Any] = {
        "JJRDM": holiday_code,
        "DJXN": academic_year,
        "LXYYDM": lxyy_code,
        "SJH": phone,
    }
    if leave_type == "leave":
        if leave_start_date:
            payload["DZ_LXKSRQ"] = leave_start_date
            payload["LXRQ"] = leave_start_date
        if leave_end_date:
            payload["DZ_LXJSRQ"] = leave_end_date
        if expected_return_date:
            payload["YJFXRQ"] = expected_return_date
        if leave_reason_code:
            payload["DZ_LXYY"] = leave_reason_code
        if leave_reason_detail:
            payload["DZ_XXLXYY"] = leave_reason_detail
        if destination_province:
            payload["YL5"] = destination_province
        if destination_city:
            payload["YL6"] = destination_city
        if destination_district:
            payload["YL7"] = destination_district
        if destination_address:
            payload["YL4"] = destination_address
        if emergency_contact:
            payload["JJLXR"] = emergency_contact
        if emergency_phone:
            payload["JJLXRDH"] = emergency_phone
        if family_phone:
            payload["JTDH"] = family_phone
        if email:
            payload["DZXX"] = email
    if note:
        payload["BZ"] = note
    if extra:
        payload.update(extra)
    return payload


def submit_holiday_registration(
    client: ClientLike,
    payload: dict[str, Any],
    *,
    referer: str | None = None,
    ensure_session: bool = True,
) -> dict[str, Any]:
    """Submit a new leave-registration record.

    .. warning::
       The submit URL is taken from the model schema returned by the
       server but cannot be tested when no holiday is open (the form
       UI itself is only rendered then).  Callers should verify the
       response when first running this in a real registration window.

    Returns the parsed JSON response, which on success typically looks
    like ``{"code": "0", ...}`` or ``{"resultCode": "00000", ...}``.
    Inspect the response and check whether subsequent calls to
    :func:`fetch_registration_history` show the new record.
    """
    referer = _ensure_referer(client, referer, ensure_session)

    # The xsfw framework expects form-encoded JSON in the data field.
    # Body shape mirrors the working query endpoints:
    #   *json=1 + bean=<json-encoded payload>
    body = {"bean": _json.dumps(payload, ensure_ascii=False)}

    resp = client.session.post(
        JJRLFXAPP_SUBMIT_URL,
        headers=xhr_headers(referer, form=True),
        data=body,
        timeout=client.timeout,
    )
    resp.raise_for_status()
    try:
        return resp.json()
    except ValueError:
        return {"_raw_response": resp.text, "_status": resp.status_code}


# ---------------------------------------------------------------------------
# Internal
# ---------------------------------------------------------------------------

def _ensure_referer(
    client: ClientLike, referer: str | None, ensure_session: bool
) -> str:
    if ensure_session:
        return bootstrap_jjrlfxapp_session(client)
    if referer is None:
        raise ValueError(
            "referer must be provided when ensure_session is False"
        )
    return referer
