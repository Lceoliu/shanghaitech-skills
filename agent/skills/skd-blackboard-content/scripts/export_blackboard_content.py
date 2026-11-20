"""Search and export Blackboard course content as text.

Credentials are read from environment variables or a credential file. The script
does not print passwords and saves session cookies only to the configured session
state path.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from skd_login.core import SKDLoginClient
from skd_login_components.blackboard import (
    BLACKBOARD_BASE_URL,
    BlackboardClient,
    BlackboardCourse,
    BlackboardTextPage,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--course-query", required=True)
    parser.add_argument("--content-query", required=True)
    parser.add_argument("--output-dir", default="output/blackboard")
    parser.add_argument("--credential-path")
    parser.add_argument("--session-state")
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--max-pages", type=int, default=120)
    parser.add_argument("--top-candidates", type=int, default=12)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-save-session", action="store_true")
    args = parser.parse_args()

    session_state = Path(
        args.session_state
        or Path(tempfile.gettempdir()) / "skd_login_blackboard_session.json"
    )
    client = SKDLoginClient(
        username=os.environ.get("SKD_USERNAME") or None,
        password=os.environ.get("SKD_PASSWORD") or None,
        credential_path=args.credential_path,
        session_state_path=session_state,
    )
    try:
        if not client.restore_or_login():
            raise RuntimeError("Unable to establish ShanghaiTech login session.")
        if not args.no_save_session:
            client.save_session_state()

        blackboard = BlackboardClient(client)
        courses = blackboard.list_courses()
        course = select_course(courses, args.course_query)
        candidates = search_course_content(
            blackboard,
            course,
            args.content_query,
            max_depth=args.max_depth,
            max_pages=args.max_pages,
        )
        if not candidates:
            raise RuntimeError(
                f"No Blackboard content matched query: {args.content_query!r}"
            )
        candidates = sorted(candidates, key=lambda item: item["score"], reverse=True)
        best = candidates[0]

        output_root = Path(args.output_dir) / slugify(course.name) / slugify(args.content_query)
        output_root.mkdir(parents=True, exist_ok=True)
        metadata_path = output_root / "metadata.json"
        candidate_path = output_root / "candidates.json"
        content_path = output_root / "content.txt"

        candidate_path.write_text(
            json.dumps(candidates[: args.top_candidates], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        if not args.dry_run:
            pages = export_candidate_text(blackboard, best, content_path)
        else:
            pages = []

        metadata = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "course": asdict(course),
            "course_query": args.course_query,
            "content_query": args.content_query,
            "selected_candidate": best,
            "content_path": str(content_path) if not args.dry_run else None,
            "candidate_path": str(candidate_path),
            "page_count": len(pages),
            "dry_run": args.dry_run,
            "session_state_path": str(session_state),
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
                    "selected": best["title"],
                    "selected_url": best["url"],
                    "content_path": str(content_path) if not args.dry_run else None,
                    "metadata_path": str(metadata_path),
                    "candidate_path": str(candidate_path),
                },
                ensure_ascii=False,
            )
        )
        return 0
    finally:
        client.close()


def select_course(courses: list[BlackboardCourse], query: str) -> BlackboardCourse:
    terms = tokenize(query)
    scored: list[tuple[int, BlackboardCourse]] = []
    for course in courses:
        haystack = normalize(" ".join([course.id, course.name, course.url]))
        score = score_terms(haystack, terms)
        if score:
            scored.append((score, course))
    if not scored:
        available = [{"id": item.id, "name": item.name} for item in courses]
        raise RuntimeError(
            "No Blackboard course matched query. Available courses: "
            + json.dumps(available, ensure_ascii=False)
        )
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def search_course_content(
    blackboard: BlackboardClient,
    course: BlackboardCourse,
    query: str,
    *,
    max_depth: int,
    max_pages: int,
) -> list[dict[str, Any]]:
    terms = tokenize(query)
    queue: list[tuple[str, str, int]] = [(course.url, course.name, 0)]
    visited: set[str] = set()
    candidates: list[dict[str, Any]] = []

    while queue and len(visited) < max_pages:
        url, label, depth = queue.pop(0)
        url = strip_fragment(url)
        if url in visited or not is_blackboard_url(url):
            continue
        visited.add(url)
        try:
            response = blackboard.resolve(url)
        except Exception:
            continue
        if response.status_code != 200 or "text/html" not in response.headers.get("Content-Type", "text/html"):
            continue

        soup = BeautifulSoup(response.text, "html.parser")
        title = extract_title(soup) or label
        page_text = normalize(soup.get_text(" ", strip=True))
        page_score = score_terms(" ".join([title, label, response.url, page_text]), terms)
        if page_score:
            candidates.append(
                candidate(
                    score=page_score,
                    title=title,
                    url=response.url,
                    kind=infer_kind(response.url),
                    source_label=label,
                    depth=depth,
                    matched_on="page",
                )
            )

        if depth >= max_depth:
            continue
        for link in soup.find_all("a", href=True):
            href = strip_fragment(urljoin(response.url, link["href"].strip()))
            if href in visited or not should_follow_blackboard_link(href):
                continue
            text = link.get_text(" ", strip=True) or href
            combined = normalize(" ".join([text, href, title]))
            link_score = score_terms(combined, terms)
            if link_score:
                candidates.append(
                    candidate(
                        score=link_score + 10,
                        title=text,
                        url=href,
                        kind=infer_kind(href),
                        source_label=title,
                        depth=depth + 1,
                        matched_on="link",
                    )
                )
            queue.append((href, text, depth + 1))

    deduped: dict[str, dict[str, Any]] = {}
    for item in candidates:
        existing = deduped.get(item["url"])
        if existing is None or item["score"] > existing["score"]:
            deduped[item["url"]] = item
    return list(deduped.values())


def export_candidate_text(
    blackboard: BlackboardClient,
    selected: dict[str, Any],
    output_path: Path,
) -> list[BlackboardTextPage]:
    url = selected["url"]
    if selected.get("kind") == "learning_unit":
        pages = blackboard.fetch_learning_unit_text_pages(url)
    else:
        pages = [blackboard.fetch_page_text(url)]
    write_text_pages(pages, output_path)
    return pages


def write_text_pages(pages: list[BlackboardTextPage], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    blocks: list[str] = []
    for index, page in enumerate(pages, start=1):
        blocks.append(f"# {index}. {page.title or 'Untitled'}")
        blocks.append(f"URL: {page.url}")
        blocks.append("")
        blocks.append(page.text)
        blocks.append("")
    output_path.write_text("\n".join(blocks).strip() + "\n", encoding="utf-8")


def candidate(
    *,
    score: int,
    title: str,
    url: str,
    kind: str,
    source_label: str,
    depth: int,
    matched_on: str,
) -> dict[str, Any]:
    return {
        "score": score,
        "title": title,
        "url": url,
        "kind": kind,
        "source_label": source_label,
        "depth": depth,
        "matched_on": matched_on,
    }


def tokenize(value: str) -> list[str]:
    text = normalize(value)
    return [part for part in re.split(r"\s+", text) if part]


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


def is_blackboard_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.netloc == urlparse(BLACKBOARD_BASE_URL).netloc


def strip_fragment(url: str) -> str:
    parsed = urlparse(url)
    return parsed._replace(fragment="").geturl()


def should_follow_blackboard_link(url: str) -> bool:
    if not is_blackboard_url(url):
        return False
    parsed = urlparse(url)
    if "/bbcswebdav/" in parsed.path:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    return any(
        marker in parsed.path
        for marker in (
            "/webapps/blackboard/",
            "/webapps/portal/",
            "/webapps/calendar/",
        )
    )


def infer_kind(url: str) -> str:
    if "displayLearningUnit" in url:
        return "learning_unit"
    return "page"


def extract_title(soup: BeautifulSoup) -> str:
    node = soup.select_one("#pageTitleDiv, h1, h2, title")
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip() if node else ""


if __name__ == "__main__":
    raise SystemExit(main())
