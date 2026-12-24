"""ShanghaiTech personal inbox, course knowledge and public faculty search. JSON in, JSON out."""

import argparse
import json
import os
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

import requests

from skd_login_components import center, center_sources, faculty, knowledge


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def poll(db, args):
    result = []
    for source in args.source if args.source is not None else center_sources.READERS:
        try:
            if not center_sources.configured(source, args):
                result.append(dict(source=source, status="error" if args.source else "skipped",
                                   reason="unconfigured"))
                continue
            if source == "mail":
                identity = [args.profile, args.account, "edge" if center_sources.edge_mail.configured() else "imap"]
            else:
                profile = os.getenv("SKD_IDS_PROFILE", "default") if source in ("blackboard", "ecourse") else args.profile
                identity = [profile]
            scope = json.dumps(identity, ensure_ascii=False)
            feed = scope if source == "mail" else json.dumps(
                [*identity, args.course, args.semester if source == "ecourse" else None], ensure_ascii=False)
            previous = set()
            if source == "mail":
                previous = {row[0] for row in db.execute("SELECT remote FROM records WHERE source=? AND scope=?",
                                                        (source, scope))}
            data = center_sources.READERS[source](args, previous)
            result.append(dict(status="ok", **center.ingest(db, source, scope, data, feed=feed)))
        except center_sources.READ_ERRORS as exc:
            result.append(dict(source=source, status="error", reason=type(exc).__name__))
    return result


def run_job(args):
    with closing(center.connect(args.db)) as db:
        reports = poll(db, args)
        for folder in args.library:
            reports.append(knowledge.index(db, folder, args.label or folder.name, notify=True))
        failed = not any(r.get("status") != "skipped" for r in reports) or any(
            r.get("status") == "error" for r in reports)
        delivered = 0
        if args.push:
            try:
                delivered = center.deliver(db, output=args.output, webhook=args.webhook)
            except (requests.RequestException, RuntimeError, ValueError, KeyError, OSError) as exc:
                reports.append(dict(source="push", status="error", reason=type(exc).__name__))
                failed = True
        emit(dict(reports=reports, delivered=delivered,
                  pending=db.execute("SELECT count(*) FROM events WHERE delivered IS NULL").fetchone()[0]))
        return int(failed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=center.default_db())
    parser.add_argument("--profile", default="default", help="mail/Piazza/Gradescope profile")
    parser.add_argument("--account", help="select an already bound edge-email address")
    parser.set_defaults(home=Path(__file__).resolve().parents[2], course="", semester=None,
                        materials=False, library=[], label=None, push=False)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("sync", "watch", "push"):
        p = sub.add_parser(name)
        dest = p.add_mutually_exclusive_group()
        dest.add_argument("--output", type=Path, help="append metadata as JSONL")
        dest.add_argument("--webhook", action="store_true", help="post metadata to SKD_CENTER_WEBHOOK")
        if name == "push":
            continue
        sources = p.add_mutually_exclusive_group()
        sources.add_argument("--source", nargs="+", choices=list(center_sources.READERS))
        sources.add_argument("--local-only", action="store_const", const=[], dest="source",
                             help="index only --library, without checking accounts")
        p.add_argument("--limit", type=int, default=20, help="initial mail and per-course Piazza window")
        p.add_argument("--course", default="", type=str.casefold)
        p.add_argument("--semester", help="E 云课堂 semester")
        p.add_argument("--materials", action="store_true", help="include course content")
        p.add_argument("--library", type=Path, action="append", default=[], help="also index this course folder")
        p.add_argument("--label", help="course name for --library")
        if name == "sync":
            p.add_argument("--push", action="store_true")
        else:
            p.set_defaults(push=True)
            p.add_argument("--minutes", type=int, default=15)
    p = sub.add_parser("index")
    p.add_argument("folder", type=Path)
    p.add_argument("--course", required=True)
    p = sub.add_parser("faculty-sync")
    p.add_argument("schools", nargs="*", metavar="SCHOOL", help=", ".join(faculty.SCHOOLS))
    for name in ("search", "inbox", "mail", "teachers"):
        p = sub.add_parser(name)
        p.add_argument("query", nargs="?", default="")
        p.add_argument("--course", "--school", default="")
        p.add_argument("--sender")
        p.add_argument("--since")
        p.add_argument("--unread", action="store_true")
        p.add_argument("--before", type=int)
        p.add_argument("--limit", type=int, default=20)
        if name in ("search", "inbox"):
            p.add_argument("--source", choices=[*center_sources.READERS, "faculty", "local"])
            p.add_argument("--kind")
        else:
            p.set_defaults(source="mail" if name == "mail" else "faculty", kind=None)
        if name == "mail":
            p.add_argument("--refresh", action="store_true")
    p = sub.add_parser("read")
    p.add_argument("id", type=int)
    p = sub.add_parser("ack")
    p.add_argument("ids", type=int, nargs="+")
    p = sub.add_parser("changes")
    p.add_argument("--after", type=int, default=0)
    p.add_argument("--limit", type=int, default=50)
    sub.add_parser("status")
    args = parser.parse_args(argv)
    if args.cmd in ("watch", "sync") and args.source == [] and not args.library:
        parser.error("--local-only requires --library")
    if hasattr(args, "limit") and not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100")
    if args.cmd == "watch":
        from apscheduler.schedulers.blocking import BlockingScheduler

        if args.minutes < 1:
            parser.error("--minutes must be positive")
        scheduler = BlockingScheduler()
        scheduler.add_job(run_job, "interval", minutes=args.minutes, args=[args], coalesce=True,
                          next_run_time=datetime.now(), max_instances=1)
        try:
            scheduler.start()
        except KeyboardInterrupt:
            scheduler.shutdown()
        return 0
    if args.cmd == "sync":
        args.push = args.push or args.webhook or bool(args.output)
        return run_job(args)
    with closing(center.connect(args.db)) as db:
        if args.cmd == "index":
            emit(knowledge.index(db, args.folder, args.course))
        elif args.cmd == "faculty-sync":
            sources = args.schools or list(faculty.SCHOOLS)
            if set(sources) - faculty.SCHOOLS.keys():
                parser.error("unknown school: choose " + ", ".join(faculty.SCHOOLS))
            results = []
            for code in sources:
                try:
                    data = center.ingest(db, "faculty", code, faculty.faculty(code), notify=False, replace=True)
                    results.append(dict(school=code, **data))
                except center_sources.READ_ERRORS as exc:
                    results.append(dict(school=code, error=type(exc).__name__))
            emit(results)
            return int(any("error" in result for result in results))
        elif args.cmd == "changes":
            batch = center.events(db, after=args.after, limit=args.limit)
            emit(dict(events=batch, cursor=batch[-1]["seq"] if batch else args.after))
        elif args.cmd == "push":
            try:
                emit(dict(delivered=center.deliver(db, output=args.output, webhook=args.webhook)))
            except (requests.RequestException, RuntimeError, ValueError, KeyError, OSError) as exc:
                emit(dict(status="error", reason=type(exc).__name__, pending=True))
                return 1
        elif args.cmd == "read":
            item = db.execute("SELECT * FROM records WHERE id=?", (args.id,)).fetchone()
            if not item:
                emit({"status": "not_found"})
                return 2
            emit(dict(item, details=json.loads(item["details"])))
        elif args.cmd == "ack":
            with db:
                cursor = db.executemany("UPDATE records SET unread=0 WHERE id=?", [(i,) for i in args.ids])
            emit(dict(marked_read=cursor.rowcount))
        elif args.cmd == "status":
            emit(dict(db=str(args.db.resolve()),
                      syncs=[dict(row) for row in db.execute("SELECT * FROM syncs ORDER BY checked DESC")],
                      unread=db.execute("SELECT count(*) FROM records WHERE unread=1").fetchone()[0],
                      pending=db.execute("SELECT count(*) FROM events WHERE delivered IS NULL").fetchone()[0]))
        else:
            refresh = []
            if args.cmd == "mail" and args.refresh:
                args.source = ["mail"]
                refresh = poll(db, args)
                args.source = "mail"
            items = center.search(db, args.query, source=args.source, kind=args.kind, course=args.course,
                                  sender=args.sender, since=args.since, unread=args.unread, before=args.before,
                                  limit=args.limit, inbox=args.cmd == "inbox")
            emit(dict(items=items, refresh=refresh, before=items[-1]["id"] if len(items) == args.limit else None))
            return int(any(r["status"] == "error" for r in refresh))
    return 0


if __name__ == "__main__":
    sys.exit(main())
