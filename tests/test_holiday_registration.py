"""Unit tests for holiday_registration (mocked HTTP)."""

from __future__ import annotations

import pytest

from skd_login import SKDLoginClient
from skd_login_components.holiday_registration import (
    HolidayRegistration,
    OpenHoliday,
    build_registration_payload,
    fetch_open_holidays,
    fetch_registration_history,
)
from skd_login_components._constants import (
    JJRLFXAPP_HISTORY_DETAIL_URL,
    JJRLFXAPP_OPEN_HOLIDAYS_URL,
)

pytestmark = pytest.mark.extras


def test_open_holiday_from_row() -> None:
    h = OpenHoliday.from_row({
        "JJRDM": "ABC123",
        "JJRMC": "2026年寒假（X月Y日-Z月W日）",
        "DJXN": "2025",
    })
    assert h.code == "ABC123"
    assert h.name.startswith("2026年寒假")
    assert h.academic_year == "2025"


def test_holiday_registration_from_row() -> None:
    r = HolidayRegistration.from_row({
        "WID": "abc",
        "JJRDM": "HCODE",
        "JJRDM_DISPLAY": "2025年暑假",
        "DJXN": "2024",
        "DJRQ": "2025-07-19",
        "LXYYDM_DISPLAY": "留校",
        "DZ_LXYY_DISPLAY": "科研实验留校",
        "DZ_LXKSRQ": "2025-07-21",
        "DZ_LXJSRQ": "2025-08-10",
        "SJH": "1380000",
        "BZ": None,
    })
    assert r.wid == "abc"
    assert r.holiday_name == "2025年暑假"
    assert r.leave_type == "留校"
    assert r.leave_reason == "科研实验留校"
    assert r.leave_start_date == "2025-07-21"
    assert r.note is None


def test_build_registration_payload_leave() -> None:
    payload = build_registration_payload(
        holiday_code="HCODE",
        academic_year="2025",
        leave_type="leave",
        phone="13800001111",
        leave_start_date="2026-02-01",
        leave_end_date="2026-02-15",
        expected_return_date="2026-02-15",
        leave_reason_code="01",
        leave_reason_detail="回家过年",
        destination_province="浙江省",
        destination_city="嘉兴市",
        destination_district="海盐县",
        destination_address="武原街道",
        emergency_contact="刘茂",
        emergency_phone="13580000000",
        family_phone="13580000000",
        email="x@example.com",
        note="备注",
    )
    assert payload["JJRDM"] == "HCODE"
    assert payload["LXYYDM"] == "0"  # leave
    assert payload["DZ_LXKSRQ"] == "2026-02-01"
    assert payload["DZ_LXJSRQ"] == "2026-02-15"
    assert payload["DZ_LXYY"] == "01"
    assert payload["DZ_XXLXYY"] == "回家过年"
    assert payload["YL5"] == "浙江省"
    assert payload["YL4"] == "武原街道"
    assert payload["JJLXR"] == "刘茂"
    assert payload["BZ"] == "备注"


def test_build_registration_payload_stay() -> None:
    payload = build_registration_payload(
        holiday_code="HCODE",
        academic_year="2025",
        leave_type="stay",
        phone="13800001111",
    )
    assert payload["LXYYDM"] == "1"  # stay
    # Stay-on-campus shouldn't include leave-only fields
    assert "DZ_LXKSRQ" not in payload
    assert "YL5" not in payload


def test_build_registration_payload_extra_overrides() -> None:
    payload = build_registration_payload(
        holiday_code="HCODE",
        academic_year="2025",
        leave_type="stay",
        phone="13800001111",
        extra={"YL1": "1", "CUSTOM_FIELD": "x"},
    )
    assert payload["YL1"] == "1"
    assert payload["CUSTOM_FIELD"] == "x"


def test_fetch_open_holidays_mocked(monkeypatch) -> None:
    client = SKDLoginClient(username="u", password="p")
    client.ensure_logged_in = lambda *, force_relogin=False: True  # type: ignore[method-assign]

    posts = []

    class Resp:
        def __init__(self, json_data, url="https://egate.shanghaitech.edu.cn/xsfw/sys/jjrlfxapp/x"):
            self._j = json_data
            self.status_code = 200
            self.url = url

        def json(self):
            return self._j

        def raise_for_status(self):
            pass

    def fake_get(url, **kw):
        return Resp({})

    def fake_post(url, **kw):
        posts.append(url)
        if url == JJRLFXAPP_OPEN_HOLIDAYS_URL:
            return Resp({"data": [
                {"JJRDM": "C1", "JJRMC": "假期1", "DJXN": "2025"},
                {"JJRDM": "C2", "JJRMC": "假期2", "DJXN": "2025"},
            ]})
        return Resp({})

    monkeypatch.setattr(client.session, "get", fake_get)
    monkeypatch.setattr(client.session, "post", fake_post)

    holidays = fetch_open_holidays(client)
    assert len(holidays) == 2
    assert holidays[0].code == "C1"
    assert holidays[1].name == "假期2"


def test_fetch_registration_history_mocked(monkeypatch) -> None:
    client = SKDLoginClient(username="u", password="p")
    client.ensure_logged_in = lambda *, force_relogin=False: True  # type: ignore[method-assign]

    class Resp:
        def __init__(self, json_data, url="https://egate.shanghaitech.edu.cn/xsfw/sys/jjrlfxapp/x"):
            self._j = json_data
            self.status_code = 200
            self.url = url

        def json(self):
            return self._j

        def raise_for_status(self):
            pass

    def fake_get(url, **kw):
        return Resp({})

    def fake_post(url, **kw):
        if url == JJRLFXAPP_HISTORY_DETAIL_URL:
            return Resp({"datas": {"xsdjlsjlbg": {"rows": [
                {"WID": "a", "JJRDM": "C1", "JJRDM_DISPLAY": "假期A",
                 "DJRQ": "2025-01-01", "LXYYDM_DISPLAY": "离校"},
            ]}}})
        return Resp({})

    monkeypatch.setattr(client.session, "get", fake_get)
    monkeypatch.setattr(client.session, "post", fake_post)

    rows = fetch_registration_history(client, page_size=5)
    assert len(rows) == 1
    assert rows[0].wid == "a"
    assert rows[0].leave_type == "离校"
