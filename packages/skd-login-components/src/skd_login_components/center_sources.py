"""Read-only adapters. Keep authentication and server-specific parsing in existing clients."""

from __future__ import annotations

import imaplib
import os
import runpy
import ssl
from contextlib import closing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from skd_login import SKDLoginClient, edge_mail
from skd_login.accounts import get_account, is_configured
from .blackboard import BlackboardClient, BLACKBOARD_BASE_URL
from .center import Entry
from .ecourse import EcourseClient, BASE_URL
from .gradescope import GradescopeClient, GradescopeError


def _text(html):
    return BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)


def _date(value):
    if not value:
        return ""
    try:
        stamp = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return ""
    return stamp.astimezone(timezone.utc).isoformat() if stamp.tzinfo else stamp.isoformat()


def mail(args, previous):
    if edge_mail.configured():
        with requests.Session() as session:
            client = edge_mail.EdgeMail(session, address=args.account)
            params = {"account_id": client.account_id, "folder": "INBOX", "limit": args.limit}
            while True:
                page = client.request("GET", "messages", params=params)
                for row in page["items"]:
                    key = f"edge:{client.account_id}:{row['id']}"
                    if key in previous:
                        return
                    message = client.message(row["id"])
                    yield Entry(key, "email", row["subject"] or "(无主题)", message.get("body_text") or "",
                                sender=row.get("sender") or "", published=row.get("received_at") or "",
                                details={"backend": "edge", "uid": row["id"],
                                         "attachments": row.get("attachment_count", 0)})
                cursor = page.get("next_cursor")
                if not previous or not cursor or cursor == params.get("before_id"):
                    break
                params["before_id"] = cursor
        return
    api = runpy.run_path(str(args.home / "skd-campus-mail/scripts/campus_mail.py"))
    account = get_account("campus-mail", args.profile)
    host, port = api["HOST"], api["PORT"]
    if account.base_url != f"imaps://{host}:{port}":
        raise ValueError("Unexpected IMAP endpoint")
    with imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=20) as conn:
        conn.login(account.username, account.password)
        status, counts = conn.select("INBOX", readonly=True)
        if status != "OK":
            raise imaplib.IMAP4.error("INBOX unavailable")
        epoch = conn.response("UIDVALIDITY")[1][0].decode("ascii")
        prefix = f"imap:{account.username}:{epoch}:"
        last = max((int(k[len(prefix):]) for k in previous if k.startswith(prefix)), default=0)
        if last:
            status, result = conn.uid("SEARCH", None, "UID", f"{last+1}:*")
            if status != "OK":
                raise imaplib.IMAP4.error("UID search failed")
            ids = [int(uid) for uid in result[0].split() if int(uid) > last]
        else:
            page = api["search"](conn, int(counts[0]), "", args.limit)
            ids = [row["uid"] for row in page["matches"]]
        for uid in sorted(ids, reverse=True):
            row = api["read_message"](conn, uid, "body")
            if row["status"] != "ok":
                raise RuntimeError("IMAP message missing during scan")
            h = row["headers"]
            yield Entry(prefix + str(uid), "email", h["subject"] or "(无主题)", row["body"],
                        sender=h["from"], published=_date(h["date"]),
                        details={"backend": "imap", "uid": uid, "truncated": row["truncated"]})


def blackboard(args, previous):
    with closing(SKDLoginClient(max_retries=1)) as core:
        if not core.restore_or_login():
            raise RuntimeError("IDS unavailable")
        client = BlackboardClient(core)
        for item in client.fetch_deadlines():
            if args.course not in item.course.casefold():
                continue
            remote = (item.raw or {}).get("itemSourceId") or item.id
            yield Entry(f"ddl:{remote}", "assignment", item.title, course=item.course, url=item.url or "",
                        details={"due": item.due, "status": item.status})
        for course in client.list_courses():
            if args.course not in course.name.casefold():
                continue
            for label, url in client.list_course_homepage_sections(course.url):
                if urlsplit(url).netloc != urlsplit(BLACKBOARD_BASE_URL).netloc or not url.startswith("https://"):
                    continue
                if args.materials and "/content/listContent" in url:
                    page = client.fetch_page_text(url)
                    yield Entry(f"resource:{course.id}:{url}", "resource", page.title or label, page.text,
                                course.name, url=url)
                    continue
                if "announcement" not in (label + url).lower() and "公告" not in label and "通知" not in label:
                    continue
                response = client.resolve(url)
                response.raise_for_status()
                soup = BeautifulSoup(response.text, "html.parser")
                for block in soup.select("#announcementList > li, li.announcement, div.announcement"):
                    heading = block.select_one("h3, h2, .title")
                    title = heading.get_text(" ", strip=True) if heading else label
                    text = block.get_text(" ", strip=True)
                    remote = block.get("id") or title
                    yield Entry(f"notice:{course.id}:{remote}", "announcement", title, text,
                                course.name, url=url)


def ecourse(args, previous):
    with closing(SKDLoginClient(max_retries=1)) as core, closing(EcourseClient(core)) as client:
        client.authenticate()
        courses = client.courses(query=args.course, semester=args.semester)
        snapshot = client.scan(query=args.course, semester=args.semester, include_submitted=True)
        for item in snapshot["items"]:
            yield Entry(f"{item['course_id']}:{item['key']}", item["kind"], item["title"] or "",
                        course=item["course_name"], url=item["url"],
                        details={k: item[k] for k in ("due", "availability", "submitted", "status")})
        for course in courses:
            cid = course["id"]
            for row in client.bulletins(cid):
                yield Entry(f"bulletin:{cid}:{row['id']}", "announcement", row.get("title") or "公告",
                            _text(row.get("content")), course["name"], url=f"{BASE_URL}/course/{cid}/bulletin",
                            published=row.get("created_at") or "")
            if args.materials:
                for row in client.activities(cid):
                    if row.get("type") in ("exam", "quiz"):
                        continue
                    yield Entry(f"resource:{cid}:{row['id']}", "resource", row.get("title") or "资料",
                                _text(row.get("description")), course["name"],
                                url=f"{BASE_URL}/course/{cid}/learning-activity",
                                details={"activity_id": row["id"]})


def gradescope(args, previous):
    account = get_account("gradescope", args.profile)
    with closing(GradescopeClient(auto_login=False)) as client:
        if not client.login(account.username, account.password):
            raise RuntimeError("Gradescope login failed")
        for course in client.list_courses():
            name = f"{course.short_name} {course.full_name}".strip()
            if args.course not in name.casefold():
                continue
            for row in client.list_assignments(course):
                yield Entry(f"{course.course_id}:{row.title}", "assignment", row.title, course=name,
                            url=row.get_url(), details={"status": row.status, "due": list(row.due_dates),
                                                       "late_status": row.late_status})


def piazza(args, previous):
    api = runpy.run_path(str(args.home / "skd-piazza-content/scripts/export_piazza_content.py"))
    account = get_account("piazza", args.profile)
    with closing(api["PiazzaClient"](email=account.username, password=account.password)) as client:
        if not client.restore_or_login():
            raise RuntimeError("Piazza login failed")
        for course in client.list_courses():
            name = f"{course.course_number} {course.name}".strip()
            if args.course not in name.casefold():
                continue
            feed = api["collect_feed"](client, course.id, max_posts=args.limit)
            for cid in api["merge_summary_ids"]([], feed, args.limit):
                post = client.get_post(course.id, cid)
                title = api["latest_history_subject"](post) or post.get("subject") or f"Post {cid}"
                kind = "announcement" if api["is_announcement"](post) else "discussion"
                yield Entry(f"{course.id}:{cid}", kind, _text(title), api["render_post"](post, course_id=course.id),
                            name, url=f"https://piazza.com/class/{course.id}/post/{post.get('nr') or cid}",
                            published=post.get("created") or "")


READERS = {"mail": mail, "blackboard": blackboard, "ecourse": ecourse, "piazza": piazza, "gradescope": gradescope}
READ_ERRORS = (OSError, ValueError, RuntimeError, KeyError, imaplib.IMAP4.error, GradescopeError, requests.RequestException)


def configured(source, args):
    if source == "mail":
        return edge_mail.configured() or is_configured("campus-mail", args.profile)
    if source in ("blackboard", "ecourse"):
        return is_configured("ids", os.getenv("SKD_IDS_PROFILE", "default")) or (
            os.getenv("SKD_USERNAME") and os.getenv("SKD_PASSWORD"))
    return is_configured(source, args.profile)
