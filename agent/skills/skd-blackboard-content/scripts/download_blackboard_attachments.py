"""Download Blackboard course attachments with a bounded, section-scoped crawl."""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import tempfile
from collections import deque
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup

from skd_login.core import SKDLoginClient
from skd_login_components.blackboard import (
    BLACKBOARD_BASE_URL,
    BlackboardClient,
    BlackboardCourse,
)


KNOWN_ATTACHMENT_EXTENSIONS = {
    ".7z",
    ".csv",
    ".doc",
    ".docx",
    ".ipynb",
    ".pdf",
    ".ppt",
    ".pptx",
    ".py",
    ".rar",
    ".txt",
    ".xls",
    ".xlsx",
    ".zip",
}
CONTENT_TYPE_EXTENSIONS = {
    "application/msword": ".doc",
    "application/pdf": ".pdf",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/zip": ".zip",
    "text/csv": ".csv",
    "text/plain": ".txt",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download attachments from a bounded Blackboard course section crawl."
    )
    parser.add_argument("--course-query", required=True)
    section_scope = parser.add_mutually_exclusive_group(required=True)
    section_scope.add_argument(
        "--section-query",
        help="Terms that must match a Blackboard course homepage section.",
    )
    section_scope.add_argument(
        "--all-sections",
        action="store_true",
        help="Explicitly crawl every course homepage section.",
    )
    parser.add_argument(
        "--file-query",
        help="Optional terms that must match an attachment name, URL, or source page.",
    )
    parser.add_argument(
        "--extension",
        action="append",
        default=[],
        help="Allowed extension such as pdf or .pptx; repeat for multiple values.",
    )
    parser.add_argument("--output-dir", default="output/blackboard")
    parser.add_argument("--credential-path")
    parser.add_argument("--session-state")
    parser.add_argument("--max-depth", type=int, default=0)
    parser.add_argument("--max-pages", type=int, default=120)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-save-session", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_depth < 0:
        raise ValueError("--max-depth must be non-negative")
    if args.max_pages < 1:
        raise ValueError("--max-pages must be positive")

    allowed_extensions = normalize_extensions(args.extension)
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
        course = select_course(blackboard.list_courses(), args.course_query)
        sections = blackboard.list_course_homepage_sections(course.url)
        selected_sections = select_sections(
            sections,
            query=args.section_query,
            all_sections=args.all_sections,
        )
        attachments, visited_page_count = crawl_attachments(
            blackboard,
            selected_sections,
            file_query=args.file_query,
            max_depth=args.max_depth,
            max_pages=args.max_pages,
        )

        scope_name = "all-sections" if args.all_sections else args.section_query
        output_root = (
            Path(args.output_dir)
            / slugify(course.name)
            / f"attachments-{slugify(scope_name or 'section')}"
        )
        output_root.mkdir(parents=True, exist_ok=True)
        sections_path = output_root / "sections.json"
        manifest_path = output_root / "manifest.json"
        downloads_dir = output_root / "downloads"

        selected_urls = {url for _, url in selected_sections}
        sections_path.write_text(
            json.dumps(
                [
                    {"label": label, "url": url, "selected": url in selected_urls}
                    for label, url in sections
                ],
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        if not args.dry_run:
            downloads_dir.mkdir(parents=True, exist_ok=True)
            for attachment in attachments:
                download_attachment(
                    blackboard,
                    attachment,
                    downloads_dir,
                    allowed_extensions=allowed_extensions,
                )

        downloaded_count = sum(
            item.get("status") == "downloaded" for item in attachments
        )
        skipped_count = sum(
            item.get("status") == "skipped_extension" for item in attachments
        )
        manifest = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "course": asdict(course),
            "course_query": args.course_query,
            "section_query": args.section_query,
            "all_sections": args.all_sections,
            "file_query": args.file_query,
            "extensions": sorted(allowed_extensions),
            "max_depth": args.max_depth,
            "max_pages": args.max_pages,
            "visited_page_count": visited_page_count,
            "selected_sections": [
                {"label": label, "url": url} for label, url in selected_sections
            ],
            "attachment_count": len(attachments),
            "downloaded_count": downloaded_count,
            "skipped_count": skipped_count,
            "dry_run": args.dry_run,
            "files": attachments,
            "downloads_dir": str(downloads_dir) if not args.dry_run else None,
            "session_state_path": str(session_state),
        }
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            json.dumps(
                {
                    "ok": True,
                    "course": course.name,
                    "attachment_count": len(attachments),
                    "downloaded_count": downloaded_count,
                    "skipped_count": skipped_count,
                    "downloads_dir": str(downloads_dir) if not args.dry_run else None,
                    "manifest_path": str(manifest_path),
                    "sections_path": str(sections_path),
                    "dry_run": args.dry_run,
                },
                ensure_ascii=False,
            )
        )
        return 0
    finally:
        client.close()


def select_course(
    courses: list[BlackboardCourse], query: str
) -> BlackboardCourse:
    terms = tokenize(query)
    matches = [
        course
        for course in courses
        if all(term in normalize(" ".join((course.id, course.name, course.url))) for term in terms)
    ]
    if not matches:
        available = [{"id": item.id, "name": item.name} for item in courses]
        raise RuntimeError(
            f"No Blackboard course matched {query!r}. Available courses: "
            + json.dumps(available, ensure_ascii=False)
        )
    return matches[0]


def select_sections(
    sections: list[tuple[str, str]],
    *,
    query: str | None,
    all_sections: bool,
) -> list[tuple[str, str]]:
    if all_sections:
        return sections
    terms = tokenize(query or "")
    matches = [
        (label, url)
        for label, url in sections
        if all(term in normalize(f"{label} {url}") for term in terms)
    ]
    if not matches:
        labels = [label for label, _ in sections]
        raise RuntimeError(
            f"No Blackboard section matched {query!r}. Available sections: "
            + json.dumps(labels, ensure_ascii=False)
        )
    return matches


def crawl_attachments(
    blackboard: BlackboardClient,
    start_sections: list[tuple[str, str]],
    *,
    file_query: str | None,
    max_depth: int,
    max_pages: int,
) -> tuple[list[dict[str, Any]], int]:
    queue = deque((url, label, 0) for label, url in start_sections)
    visited: set[str] = set()
    seen_attachments: set[str] = set()
    attachments: list[dict[str, Any]] = []
    file_terms = tokenize(file_query or "")

    while queue and len(visited) < max_pages:
        url, label, depth = queue.popleft()
        url = strip_fragment(url)
        if url in visited or not is_blackboard_url(url):
            continue
        visited.add(url)

        response = blackboard.resolve(url)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").lower()
        if "text/html" not in content_type:
            continue

        soup = BeautifulSoup(response.text, "html.parser")
        source_label = page_title(soup, label)
        for anchor in soup.find_all("a", href=True):
            href = strip_fragment(urljoin(response.url, anchor["href"].strip()))
            name = link_name(" ".join(anchor.stripped_strings), href)
            if is_attachment_url(href):
                haystack = normalize(f"{name} {href} {source_label}")
                if file_terms and not all(term in haystack for term in file_terms):
                    continue
                if href not in seen_attachments:
                    seen_attachments.add(href)
                    attachments.append(
                        {
                            "name": name,
                            "url": href,
                            "source_label": source_label,
                            "source_url": response.url,
                            "status": "pending",
                        }
                    )
                continue
            if depth < max_depth and href not in visited and should_follow(href):
                queue.append((href, name, depth + 1))

    return attachments, len(visited)


def download_attachment(
    blackboard: BlackboardClient,
    attachment: dict[str, Any],
    output_dir: Path,
    *,
    allowed_extensions: set[str],
) -> None:
    response = blackboard.client.session.get(
        attachment["url"],
        timeout=blackboard.client.timeout,
        allow_redirects=True,
        verify=blackboard.verify_tls,
        stream=True,
    )
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
    if content_type == "text/html":
        response.close()
        raise RuntimeError(f"Attachment resolved to HTML instead of a file: {attachment['url']}")

    filename = response_filename(
        response.headers.get("Content-Disposition", ""),
        response.url,
        attachment["name"],
        content_type,
    )
    suffix = Path(filename).suffix.lower()
    attachment.update(
        {
            "content_type": response.headers.get("Content-Type", ""),
            "response_url": response.url,
            "filename": filename,
        }
    )
    if allowed_extensions and suffix not in allowed_extensions:
        attachment["status"] = "skipped_extension"
        response.close()
        return

    target = unique_path(output_dir / filename)
    size_bytes = 0
    with target.open("wb") as file_handle:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                file_handle.write(chunk)
                size_bytes += len(chunk)
    response.close()
    attachment.update(
        {
            "status": "downloaded",
            "saved_path": str(target),
            "size_bytes": size_bytes,
        }
    )


def response_filename(
    content_disposition: str,
    response_url: str,
    suggested_name: str,
    content_type: str,
) -> str:
    disposition_name = content_disposition_filename(content_disposition)
    response_name = unquote(posixpath.basename(urlparse(response_url).path))
    filename = disposition_name or suggested_name or response_name or "downloaded_file"
    filename = safe_filename(filename)

    if not Path(filename).suffix:
        response_suffix = Path(response_name).suffix
        if response_suffix:
            filename += response_suffix
        elif content_type in CONTENT_TYPE_EXTENSIONS:
            filename += CONTENT_TYPE_EXTENSIONS[content_type]
    return filename


def content_disposition_filename(value: str) -> str | None:
    regular_name: str | None = None
    for part in value.split(";")[1:]:
        key, separator, raw_value = part.strip().partition("=")
        if not separator:
            continue
        raw_value = raw_value.strip().strip('"')
        if key.lower() == "filename*":
            encoded = raw_value.split("''", 1)[-1]
            return unquote(encoded)
        if key.lower() == "filename":
            regular_name = unquote(raw_value)
    return regular_name


def normalize_extensions(values: list[str]) -> set[str]:
    extensions: set[str] = set()
    for value in values:
        cleaned = value.strip().lower()
        if cleaned:
            extensions.add(cleaned if cleaned.startswith(".") else f".{cleaned}")
    return extensions


def is_blackboard_url(url: str) -> bool:
    return urlparse(url).netloc == urlparse(BLACKBOARD_BASE_URL).netloc


def is_attachment_url(url: str) -> bool:
    path = unquote(urlparse(url).path).lower()
    return "/bbcswebdav/" in path or Path(path).suffix in KNOWN_ATTACHMENT_EXTENSIONS


def should_follow(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not is_blackboard_url(url):
        return False
    if "/bbcswebdav/" in parsed.path:
        return False
    return any(
        marker in parsed.path
        for marker in ("/webapps/blackboard/", "/webapps/portal/")
    )


def page_title(soup: BeautifulSoup, fallback: str) -> str:
    node = soup.select_one("#pageTitleDiv, h1, h2, title")
    if node is None:
        return fallback
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()


def link_name(text: str, url: str) -> str:
    text = " ".join((text or "").split()).strip()
    basename = unquote(posixpath.basename(urlparse(url).path))
    return text or basename or "downloaded_file"


def strip_fragment(url: str) -> str:
    parsed = urlparse(url)
    return parsed._replace(fragment="").geturl()


def safe_filename(value: str) -> str:
    value = posixpath.basename(value.replace("\\", "/"))
    value = re.sub(r'[\\/:*?"<>|]+', "_", value).strip(" .")
    value = re.sub(r"\s+", " ", value)
    return value[:180] or "downloaded_file"


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    index = 2
    while True:
        candidate = path.with_name(f"{path.stem}-{index}{path.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip().lower()


def tokenize(value: str) -> list[str]:
    return [item for item in re.split(r"\s+", normalize(value)) if item]


def slugify(value: str) -> str:
    text = re.sub(r"\s+", "-", value.strip().lower())
    text = re.sub(r'[\\/:*?"<>|]+', "-", text)
    text = re.sub(r"-+", "-", text).strip("-")
    return text[:120] or "untitled"


if __name__ == "__main__":
    raise SystemExit(main())
