"""eGate: one reviewed request per execution. No unattended sign-in or retries."""

import argparse
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from skd_login import SKDLoginClient
from skd_login_components import holiday_registration as holidays
from egate import resolve_service_card

CHINA = timezone(timedelta(hours=8))
SERVICES = {"room": "图书馆空间预约", "leave": "学生请假", "holiday": "假期离返校登记"}


def validate(plan):
    action = plan["action"]
    if action == "holiday":
        if plan["leave_type"] not in ("leave", "stay") or "extra" in plan:
            raise ValueError("只允许 leave/stay 和明确的登记字段")
        if plan["leave_type"] == "leave":
            for name in ("leave_start_date", "leave_end_date", "expected_return_date"):
                date.fromisoformat(plan[name])
            if not plan["leave_start_date"] <= plan["leave_end_date"] <= plan["expected_return_date"]:
                raise ValueError("离返校日期顺序错误")
        return holidays.build_registration_payload(**{k: v for k, v in plan.items() if k != "action"})
    if action == "room":
        day = date.fromisoformat(plan["date"])
        start, end = (datetime.fromisoformat(f"{day}T{plan[k]}:00+08:00") for k in ("start", "end"))
        if not timedelta(0) < end - start <= timedelta(hours=4) or start <= datetime.now(CHINA):
            raise ValueError("讨论室时段须在未来且不超过四小时")
        if not re.fullmatch(r"讨论室[\w-]+", plan["room"]):
            raise ValueError("请使用完整房间名，例如讨论室201")
        people = plan["participants"]
        if not isinstance(people, list) or len(set(people)) < 2 or any(not x.strip() for x in people):
            raise ValueError("除预约人外至少需要两名真实参与者")
        if not plan["type"].strip() or not plan["topic"].strip():
            raise ValueError("需指定预约类型与主题")
    elif action == "leave":
        if datetime.fromisoformat(plan["start"]) >= datetime.fromisoformat(plan["end"]):
            raise ValueError("请假结束时间须晚于开始时间")
        if not plan["reason"].strip() or not plan["type"].strip():
            raise ValueError("请提供真实请假原因和类型")
    else:
        raise ValueError("未知事务")
    return plan


def _official(frame):
    target = urlsplit(frame.url)
    if target.scheme != "https" or not (target.hostname or "").endswith(".shanghaitech.edu.cn"):
        raise ValueError("未处于学校官方站点，请在浏览器完成登录")


def _field(frame, scope, name, value, *, choice=False):
    field = scope.get_by_label(re.compile(r"^\s*\*?\s*" + re.escape(name)))
    if not field.count():
        row = scope.get_by_text(re.compile(r"^\s*\*?\s*" + re.escape(name) + r"\s*[:：]?$")).locator(
            "xpath=ancestor::*[.//input or .//textarea or .//select][1]")
        field = row.locator("input:not([type=hidden]),textarea,select").filter(visible=True)
    if field.evaluate("element => element.tagName") == "SELECT":
        field.select_option(label=value)
    elif choice:
        field.click()
        frame.get_by_text(value, exact=True).filter(visible=True).click()
    else:
        field.fill(value)
        field.blur()
        if field.input_value() != value:
            raise ValueError(f"网页未保留 {name}，请在官网核对")


def fill_form(frame, plan):
    _official(frame)
    if plan["action"] == "room":
        frame.get_by_text("讨论室", exact=True).filter(visible=True).click()
        label = frame.get_by_text(plan["room"], exact=True).filter(visible=True)
        card = label.locator('xpath=ancestor::*[.//*[normalize-space(text())="预约"]][1]')
        card.get_by_text("预约", exact=True).click()
        submit = frame.get_by_text("提交", exact=True).filter(visible=True)
        submit.wait_for()
        form = submit.locator("xpath=ancestor::*[.//*[contains(text(),'预约主题')]][1]")
        form.get_by_text(plan["room"], exact=True).first.wait_for()
        day = date.fromisoformat(plan["date"])
        date_cell = form.locator(f'[data-date="{day}"], [title="{day}"]')
        if not date_cell.count():
            # The desktop guide shows seven consecutive day numbers without a month.
            days = form.get_by_text(re.compile(r"^(?:0?[1-9]|[12]\d|3[01])$")).filter(visible=True)
            today = datetime.now(CHINA).date()
            expected = [today + timedelta(days=i) for i in range(7)]
            if day not in expected or [int(v) for v in days.all_inner_texts()] != [v.day for v in expected]:
                raise ValueError("无法唯一确定预约日期，未提交")
            date_cell = days.nth(expected.index(day))
        date_cell.click()
        for name, value in (("预约时间", f"{plan['start']}-{plan['end']}"),
                            ("预约类型", plan["type"]), ("预约主题", plan["topic"])):
            _field(frame, form, name, value, choice=True)
        for person in plan["participants"]:
            search = form.get_by_placeholder("输入姓名搜索")
            search.fill(person)
            frame.get_by_text(person, exact=True).filter(visible=True).click()
    else:
        frame.get_by_text("我要请假", exact=True).filter(visible=True).click()
        submit = frame.get_by_text(re.compile(r"^(提交|提交申请)$")).filter(visible=True)
        submit.wait_for()
        form = submit.locator("xpath=ancestor::*[.//*[contains(text(),'请假原因') or contains(text(),'请假事由')]][1]")
        for key, name in (("type", "请假类型"), ("start", "请假开始时间"), ("end", "请假结束时间"),
                          ("reason", "请假原因"), ("contact", "紧急联系人"), ("phone", "紧急联系人电话")):
            if key in plan:
                _field(frame, form, name, plan[key], choice=key == "type")
    return submit


def reserve_attempt(path, plan):
    # Keep the lock even on a timeout: the remote server may have accepted the request.
    with path.open("x", encoding="utf-8") as file:
        json.dump({"action": plan["action"], "status": "check_required",
                   "time": datetime.now(CHINA).isoformat()}, file)


def submit_form(frame, submit, plan, receipt):
    from playwright.sync_api import TimeoutError as BrowserTimeout

    _official(frame)
    success = frame.get_by_text(re.compile(r"^(预约成功|提交成功|申请成功|请假申请提交成功)[！!。]?$")).filter(visible=True)
    if success.count() or submit.count() != 1 or not submit.is_enabled():
        raise ValueError("提交目标不唯一、不可用或已存在回执")
    reserve_attempt(receipt, plan)
    submit.click()
    try:
        success.wait_for(timeout=12000)
    except BrowserTimeout:
        return {"status": "check_required", "reason": "请查看我的预约或我的请假，不要重复提交"}
    return {"status": "confirmed", "message": success.inner_text()}


def browser_action(plan, receipt, confirm):
    from playwright.sync_api import sync_playwright

    entry = resolve_service_card(SERVICES[plan["action"]])
    if not entry or urlsplit(entry).hostname != "egate-new.shanghaitech.edu.cn":
        raise ValueError("未找到唯一服务卡片，未启动申请")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=False)
        try:
            page = browser.new_page()
            page.goto(entry, wait_until="domcontentloaded")
            input("请在官方窗口完成登录并进入对应服务首页，按回车继续：")
            page = page.context.pages[-1]
            marker = "讨论室" if plan["action"] == "room" else "我要请假"
            frames = [frame for frame in page.frames
                      if frame.get_by_text(marker, exact=True).filter(visible=True).count()]
            if len(frames) != 1:
                raise ValueError("未定位唯一服务页面，不提交")
            frame = frames[0]
            page.set_default_timeout(6000)
            submit = fill_form(frame, plan)
            print("请核对页面显示的对象、日期、时段和所有字段；补齐官网要求的证明材料。")
            if not confirm:
                input("仅预填，回车关闭。")
                return {"status": "preview"}
            if input("确认当前表单无误并提交一次，请输入 SUBMIT：") != "SUBMIT":
                return {"status": "cancelled"}
            result = submit_form(frame, submit, plan, receipt)
            if result["status"] != "confirmed":
                input("未看到明确成功提示，请在当前窗口核对记录，回车关闭。")
            return result
        finally:
            browser.close()


def holiday_action(client, plan=None, receipt=None):
    referer = holidays.bootstrap_jjrlfxapp_session(client)
    options = dict(referer=referer, ensure_session=False)
    available = holidays.fetch_open_holidays(client, **options)
    history = holidays.fetch_registration_history(client, page_size=100, **options)
    if plan is None:
        return {"open": [dict(code=h.code, year=h.academic_year, name=h.name) for h in available],
                "history": [dict(code=r.holiday_code, date=r.register_date, type=r.leave_type) for r in history]}
    code = plan["holiday_code"]
    if not any(h.code == code and h.academic_year == plan["academic_year"] for h in available):
        raise ValueError("该学年假期未开放")
    if any(r.holiday_code == code and r.academic_year in (None, plan["academic_year"]) for r in history):
        raise ValueError("已有登记记录，不重复提交")
    payload = validate(plan)
    reserve_attempt(receipt, plan)
    response = holidays.submit_holiday_registration(client, payload, **options)
    after = holidays.fetch_registration_history(client, page_size=100, **options)
    ids = {r.wid for r in history}
    new = [r for r in after if r.holiday_code == code and r.wid and r.wid not in ids
           and r.academic_year in (None, plan["academic_year"])]
    return {"status": "confirmed" if len(new) == 1 else "check_required",
            "record": new[0].wid if len(new) == 1 else None,
            "server_code": response.get("code", response.get("resultCode"))}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["preview", "fill", "submit", "holidays", "receipt"])
    p.add_argument("file", type=Path, nargs="?")
    p.add_argument("--confirm", action="store_true")
    args = p.parse_args(argv)
    if args.command == "holidays":
        with closing(SKDLoginClient(max_retries=1)) as client:
            result = holiday_action(client)
    else:
        if not args.file:
            p.error("请提供本地申请 JSON 文件")
        receipt = args.file.with_name(args.file.name + ".receipt.json")
        if args.command == "receipt":
            print(receipt.read_text(encoding="utf-8"))
            return 0
        plan = json.loads(args.file.read_text(encoding="utf-8-sig"))
        validate(plan)
        if args.command == "preview":
            result = {"status": "preview", "service": SERVICES[plan["action"]], "fields": plan}
        else:
            submit = args.command == "submit"
            if submit and not args.confirm:
                p.error("先核对 preview；提交须明确 --confirm")
            if receipt.exists():
                p.error("已尝试过该申请，请核对回执和官网，不重复提交")
            if plan["action"] == "holiday":
                if not submit:
                    p.error("假期登记请先使用 preview")
                with closing(SKDLoginClient(max_retries=1)) as client:
                    result = holiday_action(client, plan, receipt)
            else:
                result = browser_action(plan, receipt, submit)
            if receipt.exists():
                receipt.write_text(json.dumps(dict(result, action=plan["action"]), ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get("status") in ("check_required", "cancelled"))


if __name__ == "__main__":
    sys.exit(main())
