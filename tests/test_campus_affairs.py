"""Use local DOM fixtures only; Chrome routes every request to synthetic markup."""

from datetime import datetime, timedelta
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "agent/skills/skd-egate/scripts"


@pytest.fixture
def affairs(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("campus_affairs", SCRIPTS / "affairs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_holiday_preview_confirm_receipt_no_duplicate(tmp_path, affairs, monkeypatch, capsys):
    plan = dict(action="holiday", holiday_code="A", academic_year="2026", leave_type="stay", phone="fixture")
    file = tmp_path / "stay.json"
    file.write_text(json.dumps(plan), encoding="utf8")
    client = MagicMock()
    monkeypatch.setattr(affairs, "SKDLoginClient", client)
    assert affairs.main(["preview", str(file)]) == 0
    with pytest.raises(SystemExit):
        affairs.main(["submit", str(file)])
    client.assert_not_called()
    h = MagicMock()
    h.fetch_open_holidays.return_value = [NS(code="A", academic_year="2026")]
    record = NS(holiday_code="A", academic_year="2026", wid="new")
    h.fetch_registration_history.side_effect = [[], [record]]
    h.build_registration_payload = affairs.holidays.build_registration_payload
    h.submit_holiday_registration.return_value = {"code": "0"}
    monkeypatch.setattr(affairs, "holidays", h)
    assert affairs.main(["submit", str(file), "--confirm"]) == 0
    assert affairs.main(["receipt", str(file)]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["record"] == "new"
    with pytest.raises(SystemExit):
        affairs.main(["submit", str(file), "--confirm"])
    h.submit_holiday_registration.assert_called_once()
    assert h.submit_holiday_registration.call_args.args[1]["LXYYDM"] == "1"


def test_holiday_timeout_cannot_repeat(tmp_path, affairs, monkeypatch):
    h = MagicMock()
    h.fetch_open_holidays.return_value = [NS(code="A", academic_year="2026")]
    h.fetch_registration_history.return_value = []
    h.submit_holiday_registration.side_effect = TimeoutError
    monkeypatch.setattr(affairs, "holidays", h)
    plan = dict(action="holiday", holiday_code="A", academic_year="2026", leave_type="stay", phone="fixture")
    file = tmp_path / "receipt"
    with pytest.raises(TimeoutError):
        affairs.holiday_action(None, plan, file)
    assert json.loads(file.read_text())["status"] == "check_required"
    with pytest.raises(FileExistsError):
        affairs.holiday_action(None, plan, file)
    h.submit_holiday_registration.assert_called_once()


def test_chrome_room_and_leave_reviewed_forms(affairs, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as api:
        try:
            browser = api.chromium.launch(channel="chrome", headless=True)
        except pw.Error as e:
            if "not found" in str(e) or "doesn't exist" in str(e):
                pytest.skip("requires Chrome")
            raise
        page = browser.new_page()
        page.set_default_timeout(1800)
        tomorrow = (datetime.now(affairs.CHINA).date() + timedelta(days=1)).isoformat()
        room = dict(action="room", room="讨论室201", date=tomorrow, start="12:00", end="13:00",
                    type="研讨", topic="课程", participants=["甲同学", "乙同学"])
        leave = dict(action="leave", type="事假", start=tomorrow+" 12:00", end=tomorrow+" 14:00", reason="示例")
        html = """<html><head><meta charset="utf-8"></head><body>
        <button>讨论室</button><article><strong>讨论室201</strong>
        <button onclick="document.querySelector('section').hidden=false">预约</button></article>
        <section hidden><strong>讨论室201</strong><button data-date="DAY">1</button>
        <label>预约时间<select><option>12:00-13:00</option></select></label>
        <label>预约类型<select><option>研讨</option></select></label>
        <label>预约主题<select><option>课程</option></select></label>
        <input placeholder="输入姓名搜索"><button>甲同学</button><button>乙同学</button>
        <button onclick="document.body.innerHTML='<p>预约成功</p>'">提交</button></section></body></html>"""
        student = """<html><head><meta charset="utf-8"></head><body>
        <button>我要请假</button><section><label>请假类型<select><option>事假</option></select></label>
        <label>请假开始时间<input></label><label>请假结束时间<input></label>
        <label>请假原因<textarea></textarea></label>
        <button onclick="document.body.innerHTML='<p>申请成功</p>'">提交申请</button></section></body></html>"""
        page.route("**/*", lambda route: route.fulfill(content_type="text/html",
                   body=html.replace("DAY", tomorrow) if route.request.url.endswith("room") else student))
        for plan in (room, leave):
            affairs.validate(plan)
            page.goto("https://egate-new.shanghaitech.edu.cn/" + plan["action"])
            submit = affairs.fill_form(page.main_frame, plan)
            assert submit.is_visible()
            receipt = tmp_path / plan["action"]
            assert not receipt.exists()
            assert affairs.submit_form(page.main_frame, submit, plan, receipt)["status"] == "confirmed"
        browser.close()
