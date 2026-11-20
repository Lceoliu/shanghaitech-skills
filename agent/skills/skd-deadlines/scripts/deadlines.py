"""Refresh or merge campus deadlines; write an optional local ICS."""

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from skd_login_components.deadlines import DeadlineItem, render_deadlines_ics
from skd_login_components.refresh_deadlines import LIVE_SOURCES, payloads

SOURCES = ("ecourse", "blackboard", "gradescope", "hydro", "nextddl")
SHANGHAI = timezone(timedelta(hours=8))


def instant(value) -> int | None:
    if value is None or value == "":
        return None
    if type(value) is int:
        datetime.fromtimestamp(value, tz=timezone.utc)
        return value if value > 0 else None
    if not isinstance(value, str):
        raise ValueError("expected a Unix timestamp in seconds or an ISO time")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return int((dt if dt.tzinfo else dt.replace(tzinfo=SHANGHAI)).timestamp())


def records(source: str, data):
    if source in ("ecourse", "hydro", "nextddl"):
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError("snapshot must contain an items array")
        if source == "hydro" and data.get("collection") != "homework":
            raise ValueError("Hydro input must be a homework list")
        return data["items"]
    if not isinstance(data, list):
        raise ValueError("expected a JSON array")
    return data


def normalize(source: str, row: dict) -> tuple[str, dict]:
    if not isinstance(row, dict) or not isinstance(row.get("title"), str) or not row["title"].strip():
        raise ValueError("deadline has no recognizable title")
    platform = source if source != "nextddl" else str(row.get("platform") or "unknown").strip().casefold()
    if platform not in (*SOURCES[:-1], "manual"):
        platform = "unknown"
    status = row.get("status") if isinstance(row.get("status"), str) else None
    submitted = row.get("submitted")
    due = row.get("due")
    hard_due = None
    additional_dates = []
    if source == "hydro":
        hard_due = instant(row.get("hard_deadline_at"))
        due = row.get("due_at") or row.get("hard_deadline_at")
        submitted = None
    elif source == "gradescope":
        dates = row.get("due_dates", [])
        if not isinstance(dates, list):
            raise ValueError("unexpected Gradescope due_dates")
        dated = [item for value in dates if (item := instant(value)) is not None]
        due = min(dated, default=None)
        additional_dates = sorted({value for value in dated if value != due})
    if source == "blackboard":
        # Blackboard's calendar adapter does not check personal submission receipts.
        submitted = None
    if source in ("gradescope", "nextddl"):
        token = " ".join((status or "").casefold().split())
        submitted = {"submitted": True, "no submission": False, "not submitted": False}.get(token)
    course = str(row.get("course_name") or row.get("course") or platform).strip()
    url = row.get("url")
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        url = None
    title = row["title"].strip()
    identity = f"{platform}:{url or course}:{row.get('id') or row.get('key') or title}"
    return identity, {
        "platform": platform, "title": title, "course": course,
        "due": instant(due), "hard_due": hard_due, "additional_dates": additional_dates, "status": status,
        "submitted": submitted if type(submitted) is bool else None, "url": url,
    }


def source_argument(text: str) -> tuple[str, Path]:
    name, separator, filename = text.partition("=")
    if name not in SOURCES or not separator or not filename:
        raise argparse.ArgumentTypeError(f"use SOURCE=FILE with one of {', '.join(SOURCES)}")
    return name, Path(filename)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=source_argument, action="append", default=[])
    parser.add_argument("--refresh", nargs="*", choices=LIVE_SOURCES, metavar="PLATFORM",
                        help="refresh every configured platform, or specify ecourse/blackboard/gradescope/hydro")
    parser.add_argument("--credential-path", type=Path, help="existing IDS credential file")
    parser.add_argument("--session-state", type=Path, help="existing IDS session")
    parser.add_argument("--ecourse-session", type=Path, help="existing E course cookie file")
    parser.add_argument("--ecourse-semester", help="E course semester filter")
    parser.add_argument("--gradescope-profile", default="default")
    parser.add_argument("--hydro-profile", default="default")
    parser.add_argument("--include-submitted", action="store_true")
    parser.add_argument("--days", type=int)
    parser.add_argument("--ics", type=Path)
    args = parser.parse_args(argv)
    if args.refresh is None and not args.source:
        parser.error("provide --refresh, --source SOURCE=FILE, or both")
    if args.refresh and len(set(args.refresh)) != len(args.refresh):
        parser.error("do not repeat a refresh platform")
    if args.days is not None and not 1 <= args.days <= 365:
        parser.error("--days must be in 1..365")

    coverage = []
    findings = {}
    for source, path in args.source:
        report = {"source": source, "file": str(path)}
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
            rows = dict(normalize(source, row) for row in records(source, payload))
        except (OSError, ValueError, TypeError, OverflowError) as error:
            coverage.append(dict(report, status="error", error=str(error)))
            continue
        findings.update(rows)
        coverage.append(dict(report, status="ok", count=len(rows)))

    if args.refresh is not None:
        skills_home = Path(__file__).resolve().parents[2]
        for source, status, payload, reason in payloads(args, skills_home):
            report = {"source": source, "mode": "live", "status": status}
            if status == "ok":
                try:
                    rows = dict(normalize(source, row) for row in records(source, payload))
                except (ValueError, TypeError, OverflowError) as error:
                    report.update(status="error", error=str(error))
                else:
                    findings.update(rows)
                    report["count"] = len(rows)
            else:
                report["error"] = reason
            coverage.append(report)

    start = int(datetime.now(timezone.utc).timestamp())
    end = start + args.days * 86400 if args.days else None
    selected = [
        (key, row) for key, row in findings.items()
        if (args.include_submitted or row["submitted"] is not True)
        and (row["due"] is None or end is None or start <= row["due"] <= end)
    ]
    selected.sort(key=lambda item: (item[1]["due"] is None, item[1]["due"] or 0, item[0]))
    failed = sum(item["status"] == "error" for item in coverage)
    successful = any(item["status"] == "ok" for item in coverage)
    result = {
        "status": "error" if not successful else "partial" if failed else "ok",
        "sources": coverage,
        "items": [row for _, row in selected],
    }
    if args.ics and not failed and successful:
        events = [
            DeadlineItem.build(stable_key=key, platform=row["platform"], title=row["title"],
                               course=row["course"], due=row["due"], status=row["status"], url=row["url"])
            for key, row in selected if row["due"] is not None
        ]
        args.ics.write_text(render_deadlines_ics(events) + "\r\n", encoding="utf-8", newline="")
        result["calendar"] = {"path": str(args.ics.resolve()), "events": len(events)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(failed) or not successful)


if __name__ == "__main__":
    raise SystemExit(main())
