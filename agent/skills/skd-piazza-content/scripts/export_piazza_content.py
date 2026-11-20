"""Export Piazza course posts and announcements as readable text.

Credentials are read from environment variables or a credential file. The script
does not print passwords and saves only session cookies to the configured
session-state path.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import string
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

PIAZZA_BASE_URL = "https://piazza.com"
LOGIC_API_URL = f"{PIAZZA_BASE_URL}/logic/api"
MAIN_API_URL = f"{PIAZZA_BASE_URL}/main/api"
DEFAULT_TIMEOUT = 30


@dataclass(frozen=True)
class PiazzaCourse:
    id: str
    name: str
    term: str
    course_number: str
    role: str


class PiazzaClient:
    """Small read-only client for Piazza's internal web API."""

    def __init__(
        self,
        *,
        email: str | None = None,
        password: str | None = None,
        credential_path: str | Path | None = None,
        session_state_path: str | Path | None = None,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        loaded_email, loaded_password = load_credentials(credential_path)
        self.email = email or loaded_email
        self.password = password or loaded_password
        self.session_state_path = Path(session_state_path) if session_state_path else None
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/126.0 Safari/537.36"
                ),
                "Accept": "application/json, text/javascript, */*; q=0.01",
            }
        )

    def close(self) -> None:
        self.session.close()

    def restore_or_login(self, *, force_login: bool = False) -> bool:
        if not force_login and self.session_state_path and self.session_state_path.exists():
            try:
                self.load_session_state()
                self.get_status()
                return True
            except (OSError, ValueError, RuntimeError, requests.RequestException):
                self.session.cookies.clear()

        if not self.email or not self.password:
            return False
        self.login(self.email, self.password)
        self.get_status()
        return True

    def load_session_state(self) -> None:
        if not self.session_state_path:
            raise ValueError("session_state_path is not set")
        payload = json.loads(self.session_state_path.read_text(encoding="utf-8"))
        cookies = payload.get("cookies")
        if not isinstance(cookies, dict):
            raise ValueError(f"Invalid Piazza session state: {self.session_state_path}")
        for name, value in cookies.items():
            if isinstance(name, str) and isinstance(value, str):
                self.session.cookies.set(name, value, domain="piazza.com")

    def save_session_state(self) -> None:
        if not self.session_state_path:
            raise ValueError("session_state_path is not set")
        self.session_state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "base_url": PIAZZA_BASE_URL,
            "cookies": self.session.cookies.get_dict(),
        }
        self.session_state_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def login(self, email: str, password: str) -> None:
        csrf_token = self._csrf_token()
        response = self.session.post(
            f"{PIAZZA_BASE_URL}/class",
            data={
                "from": "/signup",
                "email": email,
                "password": password,
                "remember": "on",
                "csrf_token": csrf_token,
            },
            timeout=self.timeout,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Piazza login failed with HTTP {response.status_code}")
        error = extract_login_error(response.text)
        if error:
            raise RuntimeError(f"Piazza login failed: {error}")
        if not self.session.cookies.get("session_id"):
            raise RuntimeError("Piazza login did not return a session cookie.")

    def _csrf_token(self) -> str:
        response = self.session.get(
            f"{PIAZZA_BASE_URL}/main/csrf_token",
            timeout=self.timeout,
        )
        if response.status_code != 200 or "CSRF_TOKEN" not in response.text:
            raise RuntimeError("Unable to retrieve Piazza CSRF token.")
        match = re.search(r'CSRF_TOKEN\s*=\s*"([^"]+)"', response.text)
        if not match:
            raise RuntimeError("Unable to parse Piazza CSRF token.")
        return match.group(1)

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        api_type: str = "logic",
    ) -> Any:
        if params is None:
            params = {}
        endpoint = MAIN_API_URL if api_type == "main" else LOGIC_API_URL
        if api_type == "logic":
            endpoint = f"{endpoint}?method={method}&aid={nonce()}"
        headers: dict[str, str] = {}
        session_id = self.session.cookies.get("session_id")
        if session_id:
            headers["CSRF-Token"] = session_id
        response = self.session.post(
            endpoint,
            data=json.dumps({"method": method, "params": params}),
            headers=headers,
            timeout=self.timeout,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Piazza API {method} failed with HTTP {response.status_code}")
        payload = response.json()
        if payload.get("error"):
            raise RuntimeError(
                f"Piazza API {method} failed: {payload.get('error')}"
            )
        return payload.get("result")

    def get_status(self) -> dict[str, Any]:
        result = self.request("user.status", {})
        if not isinstance(result, dict) or not result.get("id"):
            raise RuntimeError("Piazza session is not authenticated.")
        return result

    def list_courses(self) -> list[PiazzaCourse]:
        status = self.get_status()
        user_id = status.get("id")
        courses: list[PiazzaCourse] = []
        for raw in status.get("networks") or []:
            if not isinstance(raw, dict):
                continue
            role = "student"
            prof_hash = raw.get("prof_hash") or []
            if user_id in prof_hash:
                role = "instructor"
            courses.append(
                PiazzaCourse(
                    id=str(raw.get("id") or ""),
                    name=str(raw.get("name") or ""),
                    term=str(raw.get("term") or ""),
                    course_number=str(raw.get("course_number") or ""),
                    role=role,
                )
            )
        return [course for course in courses if course.id]

    def feed(self, course_id: str, *, limit: int, offset: int = 0) -> dict[str, Any]:
        result = self.request(
            "network.get_my_feed",
            {"nid": course_id, "limit": limit, "offset": offset, "sort": "updated"},
        )
        return result if isinstance(result, dict) else {}

    def search(self, course_id: str, query: str) -> Any:
        result = self.request("network.search", {"nid": course_id, "query": query})
        return result

    def get_post(self, course_id: str, cid: str | int) -> dict[str, Any]:
        result = self.request(
            "content.get",
            {"nid": course_id, "cid": cid, "student_view": None},
        )
        return result if isinstance(result, dict) else {}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--course-url")
    parser.add_argument("--course-id")
    parser.add_argument("--course-query")
    parser.add_argument("--query")
    parser.add_argument("--output-dir", default="output/piazza")
    parser.add_argument("--profile", help="Locally configured Piazza profile")
    parser.add_argument("--credential-path")
    parser.add_argument("--session-state")
    parser.add_argument("--max-posts", type=int, default=120)
    parser.add_argument("--search-limit", type=int, default=60)
    parser.add_argument("--list-courses", action="store_true")
    parser.add_argument("--force-login", action="store_true")
    parser.add_argument("--no-save-session", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    from skd_login.accounts import AccountError, get_account, is_configured

    email = os.environ.get("PIAZZA_EMAIL") or None
    password = os.environ.get("PIAZZA_PASSWORD") or None
    session_state = None
    try:
        if args.profile or (not (args.credential_path or args.session_state) and is_configured("piazza")):
            if args.credential_path or args.session_state:
                parser.error("--profile cannot be combined with a legacy credential or session file")
            account = get_account("piazza", args.profile or "default")
            email, password = account.username, account.password
        else:
            session_state = Path(args.session_state or Path(tempfile.gettempdir()) / "skd_login_piazza_session.json")
    except AccountError as error:
        parser.exit(1, f"{error}\n")
    client = PiazzaClient(
        email=email, password=password, credential_path=args.credential_path, session_state_path=session_state,
    )
    try:
        if not client.restore_or_login(force_login=args.force_login):
            raise RuntimeError("Unable to establish Piazza login session.")
        if session_state is not None and not args.no_save_session:
            client.save_session_state()

        courses = client.list_courses()
        output_root = Path(args.output_dir)
        output_root.mkdir(parents=True, exist_ok=True)
        courses_path = output_root / "courses.json"
        courses_path.write_text(
            json.dumps([course.__dict__ for course in courses], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        if args.list_courses and not any([args.course_url, args.course_id, args.course_query]):
            print(
                json.dumps(
                    {
                        "ok": True,
                        "courses_path": str(courses_path),
                        "course_count": len(courses),
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        course = select_course(
            courses,
            course_url=args.course_url,
            course_id=args.course_id,
            course_query=args.course_query,
        )
        course_root = output_root / slugify(f"{course.course_number} {course.name} {course.id}")
        course_root.mkdir(parents=True, exist_ok=True)

        feed_summaries = collect_feed(client, course.id, max_posts=args.max_posts)
        search_summaries: list[dict[str, Any]] = []
        if args.query:
            search_summaries = collect_search(
                client,
                course.id,
                args.query,
                limit=args.search_limit,
            )
        summary_ids = merge_summary_ids(search_summaries, feed_summaries, args.max_posts)

        posts: list[dict[str, Any]] = []
        if not args.dry_run:
            for cid in summary_ids:
                try:
                    posts.append(client.get_post(course.id, cid))
                except (ValueError, RuntimeError, requests.RequestException) as exc:
                    posts.append({"id": cid, "subject": f"[fetch failed] {cid}", "error": str(exc)})
                time.sleep(0.05)

        rendered = [render_post(post, course_id=course.id) for post in posts]
        announcements = [
            text for post, text in zip(posts, rendered) if is_announcement(post)
        ]
        matches = filter_matches(rendered, args.query) if args.query else []

        posts_path = course_root / "posts.txt"
        announcements_path = course_root / "announcements.txt"
        matches_path = course_root / "matches.txt"
        jsonl_path = course_root / "posts.jsonl"
        metadata_path = course_root / "metadata.json"

        if not args.dry_run:
            posts_path.write_text(join_blocks(rendered), encoding="utf-8")
            announcements_path.write_text(join_blocks(announcements), encoding="utf-8")
            matches_path.write_text(join_blocks(matches), encoding="utf-8")
            with jsonl_path.open("w", encoding="utf-8") as handle:
                for post in posts:
                    handle.write(json.dumps(post, ensure_ascii=False) + "\n")

        metadata = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "course": course.__dict__,
            "query": args.query,
            "course_url": f"{PIAZZA_BASE_URL}/class/{course.id}",
            "courses_path": str(courses_path),
            "posts_path": str(posts_path) if not args.dry_run else None,
            "announcements_path": str(announcements_path) if not args.dry_run else None,
            "matches_path": str(matches_path) if not args.dry_run else None,
            "posts_jsonl_path": str(jsonl_path) if not args.dry_run else None,
            "feed_summary_count": len(feed_summaries),
            "search_summary_count": len(search_summaries),
            "post_count": len(posts),
            "announcement_count": len(announcements),
            "match_count": len(matches),
            "session_state_path": str(session_state) if session_state else None,
            "dry_run": args.dry_run,
        }
        metadata_path.write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            json.dumps(
                {
                    "ok": True,
                    "course": course.name,
                    "course_id": course.id,
                    "query": args.query,
                    "post_count": len(posts),
                    "announcement_count": len(announcements),
                    "match_count": len(matches),
                    "metadata_path": str(metadata_path),
                    "matches_path": str(matches_path) if not args.dry_run else None,
                    "announcements_path": str(announcements_path) if not args.dry_run else None,
                    "posts_path": str(posts_path) if not args.dry_run else None,
                },
                ensure_ascii=False,
            )
        )
        return 0
    finally:
        client.close()


def load_credentials(path: str | Path | None) -> tuple[str | None, str | None]:
    if not path:
        return None, None
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Invalid credential file: {path}")
    email = payload.get("email") or payload.get("username")
    password = payload.get("password")
    return (
        email if isinstance(email, str) else None,
        password if isinstance(password, str) else None,
    )


def extract_login_error(html: str) -> str:
    match = re.search(r'var\s+error_msg\s*=\s*"([^"]+)"', html, flags=re.I)
    return unescape(match.group(1)).strip() if match else ""


def nonce() -> str:
    stamp = base36(int(time.time() * 1000))
    suffix = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(5))
    return f"{stamp}{suffix}"


def base36(value: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    if value == 0:
        return "0"
    parts: list[str] = []
    while value:
        value, remainder = divmod(value, 36)
        parts.append(chars[remainder])
    return "".join(reversed(parts))


def select_course(
    courses: list[PiazzaCourse],
    *,
    course_url: str | None,
    course_id: str | None,
    course_query: str | None,
) -> PiazzaCourse:
    requested_id = course_id or parse_course_id(course_url)
    if requested_id:
        for course in courses:
            if course.id == requested_id:
                return course
        raise RuntimeError(f"Piazza course id is not visible to this account: {requested_id}")

    if course_query:
        terms = tokenize(course_query)
        scored: list[tuple[int, PiazzaCourse]] = []
        for course in courses:
            haystack = normalize(
                " ".join([course.id, course.name, course.term, course.course_number])
            )
            score = score_terms(haystack, terms)
            if score:
                scored.append((score, course))
        if scored:
            scored.sort(key=lambda item: item[0], reverse=True)
            return scored[0][1]
        available = [course.__dict__ for course in courses]
        raise RuntimeError(
            "No Piazza course matched query. Available courses: "
            + json.dumps(available, ensure_ascii=False)
        )

    if len(courses) == 1:
        return courses[0]
    raise RuntimeError("Multiple Piazza courses are visible; provide --course-url or --course-query.")


def parse_course_id(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url)
    match = re.search(r"/class/([^/?#]+)", parsed.path)
    return match.group(1) if match else None


def collect_feed(client: PiazzaClient, course_id: str, *, max_posts: int) -> list[dict[str, Any]]:
    feed = client.feed(course_id, limit=max_posts, offset=0)
    items = feed.get("feed") if isinstance(feed, dict) else []
    return [item for item in items if isinstance(item, dict)]


def collect_search(
    client: PiazzaClient,
    course_id: str,
    query: str,
    *,
    limit: int,
) -> list[dict[str, Any]]:
    result = client.search(course_id, query)
    if isinstance(result, list):
        raw = result
    elif isinstance(result, dict):
        raw = result.get("feed") or result.get("results") or result.get("posts") or []
    else:
        raw = []
    items = [item for item in raw if isinstance(item, dict)]
    return items[:limit]


def merge_summary_ids(
    search_summaries: list[dict[str, Any]],
    feed_summaries: list[dict[str, Any]],
    max_posts: int,
) -> list[str]:
    ids: list[str] = []
    for item in [*search_summaries, *feed_summaries]:
        cid = item.get("id") or item.get("cid")
        if cid is None:
            continue
        value = str(cid)
        if value not in ids:
            ids.append(value)
        if len(ids) >= max_posts:
            break
    return ids


def render_post(post: dict[str, Any], *, course_id: str | None = None) -> str:
    lines: list[str] = []
    cid = post.get("id") or post.get("cid") or ""
    nr = post.get("nr") or cid
    subject = text_from_value(
        post.get("subject") or post.get("title") or latest_history_subject(post)
    )
    nid = course_id or post.get("nid") or ""
    lines.append(f"# Post {nr}: {subject or 'Untitled'}")
    lines.append(f"URL: {PIAZZA_BASE_URL}/class/{nid}/post/{nr}")
    if cid and cid != nr:
        lines.append(f"Internal ID: {cid}")
    lines.append(f"Type: {post.get('type', '')}")
    if post.get("created"):
        lines.append(f"Created: {post['created']}")
    folders = post.get("folders") or post.get("tags") or []
    if folders:
        lines.append(f"Folders: {', '.join(map(str, folders))}")
    config = post.get("config") if isinstance(post.get("config"), dict) else {}
    if config:
        flags = [key for key in ("is_announcement", "pinned", "good_note") if config.get(key)]
        if flags:
            lines.append(f"Flags: {', '.join(flags)}")
    lines.append("")

    body = latest_history_text(post) or text_from_value(post.get("content") or "")
    if body:
        lines.append("## Body")
        lines.append(body)
        lines.append("")

    children = post.get("children") if isinstance(post.get("children"), list) else []
    for child in children:
        lines.extend(render_child(child))

    extras = collect_extra_text(post)
    if extras:
        lines.append("## Additional Text")
        lines.extend(extras)
        lines.append("")

    if post.get("error"):
        lines.append(f"Fetch error: {post['error']}")
    return "\n".join(line.rstrip() for line in lines).strip()


def render_child(child: dict[str, Any], *, level: int = 2) -> list[str]:
    ctype = str(child.get("type") or "child")
    heading = child_heading(ctype)
    lines = [f"{'#' * level} {heading}"]
    content = latest_history_text(child)
    if not content:
        content = text_from_value(child.get("subject") or child.get("content") or "")
    if content:
        lines.append(content)
    nested = child.get("children") if isinstance(child.get("children"), list) else []
    for item in nested:
        lines.extend(render_child(item, level=min(level + 1, 4)))
    lines.append("")
    return lines


def child_heading(ctype: str) -> str:
    labels = {
        "i_answer": "Instructor/TA Answer",
        "s_answer": "Student Answer",
        "followup": "Follow-up",
        "feedback": "Reply",
    }
    return labels.get(ctype, ctype.replace("_", " ").title())


def latest_history_text(item: dict[str, Any]) -> str:
    latest = latest_history_entry(item)
    if latest:
        value = latest.get("content") or latest.get("subject")
        return text_from_value(value)
    return ""


def latest_history_subject(item: dict[str, Any]) -> str:
    latest = latest_history_entry(item)
    if latest:
        return text_from_value(latest.get("subject"))
    return ""


def latest_history_entry(item: dict[str, Any]) -> dict[str, Any] | None:
    history = item.get("history")
    if isinstance(history, list) and history:
        entries = [entry for entry in history if isinstance(entry, dict)]
        if not entries:
            return None
        if any(entry.get("created") for entry in entries):
            return max(entries, key=lambda entry: str(entry.get("created") or ""))
        return entries[0]
    return None


def collect_extra_text(post: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    seen: set[str] = set()
    for key in ("i_answer", "s_answer", "tag_good_arr"):
        value = post.get(key)
        if not value:
            continue
        text = text_from_value(value)
        if text and text not in seen:
            seen.add(text)
            texts.append(text)
    return texts


def is_announcement(post: dict[str, Any]) -> bool:
    config = post.get("config") if isinstance(post.get("config"), dict) else {}
    if config.get("is_announcement"):
        return True
    haystack = normalize(
        " ".join(
            [
                str(post.get("subject") or ""),
                " ".join(map(str, post.get("folders") or [])),
                " ".join(map(str, post.get("tags") or [])),
            ]
        )
    )
    return "announcement" in haystack


def filter_matches(blocks: list[str], query: str | None) -> list[str]:
    if not query:
        return []
    terms = tokenize(query)
    return [block for block in blocks if score_terms(normalize(block), terms)]


def text_from_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    text = str(value)
    if "<" in text and ">" in text:
        soup = BeautifulSoup(text, "html.parser")
        for node in soup(["script", "style"]):
            node.decompose()
        text = soup.get_text("\n", strip=True)
    text = unescape(text)
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def tokenize(value: str) -> list[str]:
    return [part for part in re.split(r"\s+", normalize(value)) if part]


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip().lower()


def score_terms(haystack: str, terms: list[str]) -> int:
    if not terms:
        return 0
    score = 0
    missing = 0
    for term in terms:
        if term in haystack:
            score += max(1, len(term))
        else:
            missing += 1
    if missing == 0:
        return score + 100
    if missing <= max(1, len(terms) // 3):
        return score
    return 0


def slugify(value: str) -> str:
    text = re.sub(r"\s+", "-", value.strip().lower())
    text = re.sub(r'[\\/:*?"<>|]+', "-", text)
    text = re.sub(r"-+", "-", text).strip("-")
    return text[:120] or "untitled"


def join_blocks(blocks: list[str]) -> str:
    if not blocks:
        return ""
    return "\n\n---\n\n".join(block for block in blocks if block.strip()).strip() + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
