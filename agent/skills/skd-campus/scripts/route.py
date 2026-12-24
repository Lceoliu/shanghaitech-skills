"""Resolve a campus platform without authenticating or running its platform tools."""

import argparse
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

CATALOG = Path(__file__).resolve().parents[1] / "references" / "platforms.json"
SCHOOL = re.compile(r"^(?:上海科技大学|上科大|shanghaitech)\s*的?[\s:：]*")


def platform_key(value: str) -> str:
    value = SCHOOL.sub("", unicodedata.normalize("NFKC", value).casefold().strip())
    if value.startswith(("https://", "http://")):
        value = urlsplit(value).hostname or value
    return " ".join(value.split())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--platform", metavar="ALIAS", help="Platform name, alias, or known URL")
    action.add_argument("--list", action="store_true", help="Print the platform catalog as JSON")
    parser.add_argument("--action", choices=("read", "submit", "receipt"), default="read")
    args = parser.parse_args()
    if args.list and args.action != "read":
        parser.error("--action requires --platform")

    platforms = json.loads(CATALOG.read_text(encoding="utf-8"))
    if args.list:
        print(json.dumps(platforms, ensure_ascii=False, indent=2))
        return 0

    key = platform_key(args.platform)
    if args.action == "read" and key in {
        "消息中心", "校园消息中心", "统一收件箱", "消息推送", "消息监测", "校邮全文搜索", "inbox",
        "知识库", "课程知识库", "校园知识库", "教师库", "教师信息数据库", "导师库", "教师查询", "faculty",
    }:
        print(json.dumps({"id": "center", "status": "packaged", "skill": "skd-campus-center"}, ensure_ascii=False))
        return 0
    if args.action == "read" and key in {"ddl", "作业总览", "跨平台ddl", "跨平台 ddl", "全部ddl", "全部 ddl"}:
        print(json.dumps({"id": "deadlines", "status": "packaged", "skill": "skd-deadlines"}, ensure_ascii=False))
        return 0
    for item in platforms:
        if any(key == platform_key(alias) for alias in (item["id"], item["name"], *item["aliases"])):
            if args.action != "read":
                route = item.get("submission_skill")
                if route is None:
                    break
                item = {**item, "read_skill": item["skill"], "skill": route, "action": args.action}
            print(json.dumps(item, ensure_ascii=False))
            return 0
    print(json.dumps({"status": "unsupported"}, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
