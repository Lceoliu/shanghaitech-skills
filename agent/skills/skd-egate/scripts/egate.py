"""Official eGate routes: public catalog, legacy attendance data, and browser-first personal services."""

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

import requests

from skd_login import SKDLoginClient
from skd_login_components.legacy_egate import (
    fetch_legacy_egate_attended_activities, fetch_legacy_egate_lecture_count,
)
from skd_login_components.portal import fetch_portal_service_catalog


EGATE_HOME = "https://egate-new.shanghaitech.edu.cn/blue/index.html#/"
STUDENT_GUIDE = "https://it.shanghaitech.edu.cn/8619/list.htm"
LIBRARY_GUIDE = "https://library.shanghaitech.edu.cn/2024/1114/c4047a1102594/page.htm"
WORKFLOWS = {
    "activities": (
        "学生活动", STUDENT_GUIDE,
        ["登录 eGate，搜索「学生活动」并进入学生端", "打开本人已参加的活动列表或活动记录",
         "读取活动名称、日期以及页面显示的签到/计次状态"],
    ),
    "leave": (
        "学生请假", STUDENT_GUIDE,
        ["登录 eGate，进入「学生事务」下的「学生请假」", "打开本人请假记录或我的申请，不点击新建或撤回",
         "按日期定位要查的申请，读取申请时间、请假时段、状态和当前审批节点（有则报告）"],
    ),
    "room-availability": (
        "图书馆讨论室", LIBRARY_GUIDE,
        ["登录 eGate，进入「空间预定」→「图书馆空间预约」→「讨论室」",
         "选用户指定的日期和时段；如果没有指定，先看页面默认日期并报明日期",
         "查看标为可用的房间和时段，读出容量和地点（有则报告），不预约"],
    ),
    "reservations": (
        "我的预约", LIBRARY_GUIDE,
        ["登录 eGate，打开「空间预定」中的图书馆空间预约服务",
         "在空间预约内打开「我的预约」，查看本人当前预约或按用户日期切换历史",
         "读取房间、开始/结束时间、状态；不点击取消、签到或提前结束"],
    ),
    "cases": (
        "我的办件", "https://it.shanghaitech.edu.cn/8601/list.htm",
        ["登录 eGate，从首页的个人工作台或任务中心打开本人已发起的事项",
         "按服务名或时间找记录，打开只读详情",
         "报告页面显示的提交时间、进度和可见审批节点，不替用户操作"],
    ),
}


SERVICE_CARDS = {
    "activities": "学生活动", "leave": "学生请假",
    "room-availability": "图书馆空间预约", "reservations": "图书馆空间预约",
}


def resolve_service_card(name):
    first = fetch_portal_service_catalog(page_number=1, page_size=100)
    pages = 1 if not first.total or len(first.services) >= first.total else (first.total + 99) // 100
    choices = set()
    catalog = first
    for page in range(1, pages + 1):
        choices.update(item.launch_url() for item in catalog.services if item.name == name and item.enabled is not False)
        if page < pages:
            catalog = fetch_portal_service_catalog(page_number=page + 1, page_size=100)
    choices.discard(None)
    return next(iter(choices)) if len(choices) == 1 else None



def browser_workflow(name):
    service, guide, steps = WORKFLOWS[name]
    return {"status": "browser_workflow", "mode": name, "service": service,
            "entry_url": EGATE_HOME, "guide_url": guide, "steps": steps}


def _text(row, *keys):
    return next((str(row[key]).strip() for key in keys if type(row.get(key)) in (str, int)
                 and str(row[key]).strip()), None)


def read_activities(payload):
    rows = payload.get("datas") if isinstance(payload, dict) else None
    if (not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
            or str(payload.get("status", 200)) != "200" or str(payload.get("code", 0)) != "0"):
        raise RuntimeError("旧 eGate 没有返回有效的本人活动列表。")
    items = []
    for row in rows:
        title = _text(row, "HDBT", "HDMC", "BT", "title", "name")
        if title is not None:
            items.append({"title": title, "date": _text(row, "HDSJ", "KSSJ", "SJ", "startTime", "date"),
                          "location": _text(row, "HDDD", "DD", "location"),
                          "attendance": _text(row, "QDZT", "ZTMC", "attendance", "status")})
    if len(items) != len(rows):
        raise RuntimeError("活动格式已变化；在 eGate 的学生活动个人列表核对。")
    return {"mode": "legacy-egate", "status": "ok", "count": len(items), "items": items}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--query", default="", help="filter a public directory page")
    action.add_argument("--lecture-count", action="store_true", help="read this semester's and total shape attendance")
    action.add_argument("--attended-activities", action="store_true", help="read own legacy activity history")
    action.add_argument("--workflow", choices=WORKFLOWS, help="resolve official signed-in browser steps")
    parser.add_argument("--resolve-card", action="store_true", help="resolve the current official service card for a browser workflow")
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--page-size", type=int, default=50)
    parser.add_argument("--credential-path", type=Path)
    parser.add_argument("--session-state", type=Path)
    parser.add_argument("--required-total", type=int, help="use only a verified total for the student's cohort")
    args = parser.parse_args(argv)
    if args.page < 1 or not 1 <= args.page_size <= 100:
        parser.error("--page must be positive and --page-size must be between 1 and 100")
    if args.resolve_card and not args.workflow:
        parser.error("--resolve-card needs --workflow")
    if args.required_total is not None and (not args.lecture_count or args.required_total < 1):
        parser.error("--required-total must be positive and used with --lecture-count")

    try:
        if args.workflow:
            result = browser_workflow(args.workflow)
            if args.resolve_card and args.workflow in SERVICE_CARDS:
                result["service_url"] = resolve_service_card(SERVICE_CARDS[args.workflow])

        elif args.lecture_count or args.attended_activities:
            with closing(SKDLoginClient(credential_path=args.credential_path, session_state_path=args.session_state,
                                        max_retries=1)) as client:
                if not client.restore_or_login():
                    raise RuntimeError("无法建立 IDS 会话。")
                if args.lecture_count:
                    counts = fetch_legacy_egate_lecture_count(client)
                    result = {"mode": "legacy-egate", "current_semester_count": counts.current_semester_count,
                              "cumulative_count": counts.cumulative_count,
                              "queried_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")}
                    if args.required_total is not None and counts.cumulative_count is not None:
                        result["required_total"] = args.required_total
                        result["remaining"] = max(0, args.required_total - counts.cumulative_count)
                else:
                    response = fetch_legacy_egate_attended_activities(client)
                    response.raise_for_status()
                    result = read_activities(response.json())
        else:
            catalog = fetch_portal_service_catalog(page_number=args.page, page_size=args.page_size)
            items = [{"id": item.wid, "name": item.name, "department": item.department,
                      "category": item.category, "url": item.launch_url()}
                     for item in catalog.search(args.query) if item.wid and item.name]
            result = {"page": args.page, "catalog_total": catalog.total, "items": items}
    except (OSError, RuntimeError, ValueError, requests.RequestException) as error:
        print(f"eGate 查询失败：{type(error).__name__}。", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
