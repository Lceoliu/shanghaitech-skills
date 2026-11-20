"""Blackboard/eLearning helpers built on top of ``SKDLoginClient``."""

from __future__ import annotations

import json
import logging
import posixpath
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import urllib3
from bs4 import BeautifulSoup

from skd_login.core import SKDLoginClient
from .deadlines import DeadlineItem, dedupe_deadlines

log = logging.getLogger(__name__)

BLACKBOARD_BASE_URL = "https://elearning.shanghaitech.edu.cn:8443"
BLACKBOARD_PORTAL_URL = (
    f"{BLACKBOARD_BASE_URL}/webapps/portal/execute/tabs/"
    "tabAction?tab_tab_group_id=_1_1"
)
BLACKBOARD_ALL_EVENTS_PATH = "/webapps/calendar/calendarData/allCourseEvents"
BLACKBOARD_PAST_DUE_PATH = "/webapps/calendar/calendarData/pastDueEvents"


@dataclass(frozen=True)
class BlackboardCourse:
    id: str
    name: str
    url: str


@dataclass(frozen=True)
class BlackboardResourceItem:
    name: str
    url: str
    kind: str = "file"


@dataclass(frozen=True)
class BlackboardResourceSection:
    label: str
    content_url: str
    item_kind: str
    items: tuple[BlackboardResourceItem, ...]


@dataclass(frozen=True)
class BlackboardCourseResources:
    course: BlackboardCourse
    sections: tuple[BlackboardResourceSection, ...]


@dataclass(frozen=True)
class BlackboardTextPage:
    title: str
    url: str
    text: str
    raw_html: str | None = None


class BlackboardClient:
    """Small requests-based Blackboard client.

    Verify HTTPS by default. Configure the system or requests CA bundle if
    the institutional CA is not already trusted.
    """

    portal_url = BLACKBOARD_PORTAL_URL

    def __init__(
        self,
        client: SKDLoginClient,
        *,
        verify_tls: bool = True,
        suppress_tls_warnings: bool = True,
        debug: bool = False,
    ) -> None:
        self.client = client
        self.verify_tls = verify_tls
        self.debug = debug
        if suppress_tls_warnings and not verify_tls:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    def resolve(self, url: str):
        """Open a Blackboard URL and follow Blackboard's auto-submit SSO form."""

        response = self.client.session.get(
            url,
            timeout=self.client.timeout,
            verify=self.verify_tls,
        )
        for _ in range(3):
            soup = BeautifulSoup(response.text, "html.parser")
            form = soup.select_one("form#autoForm")
            if form is None:
                self._debug_response(response)
                return response

            action = form.get("action")
            if not action:
                self._debug_response(response)
                return response

            payload = {
                input_tag["name"]: input_tag.get("value", "")
                for input_tag in form.select("input[name]")
            }
            response = self.client.session.post(
                urljoin(response.url, action),
                data=payload,
                timeout=self.client.timeout,
                verify=self.verify_tls,
            )

        self._debug_response(response)
        return response

    def list_courses(self) -> list[BlackboardCourse]:
        response = self.resolve(self.portal_url)
        _ensure_success(response)
        soup = BeautifulSoup(response.text, "html.parser")
        courses: list[BlackboardCourse] = []
        seen_ids: set[str] = set()

        for course_element in soup.select("ul.courseListing li"):
            a_tag = course_element.find("a", href=True)
            if a_tag is None:
                continue

            course_url = a_tag["href"].strip()
            course_name = " ".join(
                text.strip()
                for text in a_tag.find_all(string=True, recursive=False)
                if text.strip()
            )
            if not course_name:
                course_name = a_tag.get_text(strip=True)

            course_id = _query_value(course_url, "id")
            if course_id is None or course_id in seen_ids:
                continue

            seen_ids.add(course_id)
            courses.append(
                BlackboardCourse(
                    id=course_id,
                    name=course_name,
                    url=urljoin(response.url, course_url),
                )
            )
        return courses

    def find_course(
        self,
        *,
        course_id: str | None = None,
        course_name_contains: str | None = None,
    ) -> BlackboardCourse:
        if course_id is None and course_name_contains is None:
            raise ValueError("Either course_id or course_name_contains must be provided.")

        for course in self.list_courses():
            if course_id is not None and course.id == course_id:
                return course
            if course_name_contains is not None and course_name_contains in course.name:
                return course
        if course_id is not None:
            raise LookupError(f"Course not found by id: {course_id}")
        raise LookupError(f"Course not found by name fragment: {course_name_contains}")

    def list_course_homepage_sections(self, course_url: str) -> list[tuple[str, str]]:
        response = self.resolve(course_url)
        _ensure_success(response)
        soup = BeautifulSoup(response.text, "html.parser")
        sections: list[tuple[str, str]] = []
        seen_urls: set[str] = set()

        for a_tag in soup.find_all("a", href=True):
            label = " ".join(a_tag.stripped_strings)
            if not label:
                continue
            raw_href = a_tag["href"].strip()
            if not raw_href or raw_href.startswith("#") or raw_href.lower().startswith("javascript:"):
                continue
            href = urljoin(response.url, raw_href)
            if not href.startswith(("http://", "https://")):
                continue
            if href == response.url or href in seen_urls:
                continue
            seen_urls.add(href)
            sections.append((label, href))
        return sections

    def get_course_homepage(
        self,
        course_url: str,
        *,
        expected_labels: list[str] | None = None,
    ) -> dict[str, str]:
        expected = {label.lower() for label in (expected_labels or ["slides"])}
        response = self.resolve(course_url)
        _ensure_success(response)
        soup = BeautifulSoup(response.text, "html.parser")
        links: dict[str, str] = {}

        for a_tag in soup.find_all("a", href=True):
            label = " ".join(a_tag.stripped_strings)
            if not label:
                continue
            normalized_label = " ".join(label.split()).lower()
            if normalized_label in expected:
                links[normalized_label] = urljoin(response.url, a_tag["href"].strip())
        return {"course_homepage_url": response.url, **links}

    def list_content_files(self, content_url: str) -> list[BlackboardResourceItem]:
        response = self.resolve(content_url)
        _ensure_success(response)
        soup = BeautifulSoup(response.text, "html.parser")
        files: list[BlackboardResourceItem] = []
        seen_urls: set[str] = set()

        for a_tag in soup.find_all("a", href=True):
            file_url = urljoin(response.url, a_tag["href"].strip())
            if "/bbcswebdav/" not in file_url or file_url in seen_urls:
                continue
            seen_urls.add(file_url)
            label = " ".join(a_tag.stripped_strings)
            if not label:
                label = unquote(posixpath.basename(urlparse(file_url).path))
            files.append(BlackboardResourceItem(name=label, url=file_url, kind="file"))
        return files

    def list_content_links(
        self,
        content_url: str,
        *,
        name_keywords: list[str] | None = None,
        href_keywords: list[str] | None = None,
        exclude_self_link: bool = True,
    ) -> list[BlackboardResourceItem]:
        response = self.resolve(content_url)
        _ensure_success(response)
        soup = BeautifulSoup(response.text, "html.parser")
        items: list[BlackboardResourceItem] = []
        seen_urls: set[str] = set()

        normalized_name_keywords = [item.lower() for item in (name_keywords or [])]
        normalized_href_keywords = [item.lower() for item in (href_keywords or [])]
        for a_tag in soup.find_all("a", href=True):
            name = " ".join(a_tag.stripped_strings)
            href = urljoin(response.url, a_tag["href"].strip())
            normalized_name = " ".join(name.split()).lower()
            normalized_href = href.lower()

            if exclude_self_link and href == response.url:
                continue
            if href in seen_urls:
                continue
            if normalized_name_keywords and not any(
                keyword in normalized_name for keyword in normalized_name_keywords
            ):
                continue
            if normalized_href_keywords and not any(
                keyword in normalized_href for keyword in normalized_href_keywords
            ):
                continue

            kind = "learning_unit" if "displayLearningUnit" in href else "link"
            seen_urls.add(href)
            items.append(BlackboardResourceItem(name=name, url=href, kind=kind))
        return items

    def get_course_resources(self, course_url: str) -> BlackboardCourseResources:
        course = self._course_from_url(course_url)
        return BlackboardCourseResources(
            course=course,
            sections=tuple(self._build_course_resource_sections(course_url)),
        )

    def fetch_deadlines(self) -> list[DeadlineItem]:
        start_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        upcoming = self._fetch_calendar_payload(BLACKBOARD_ALL_EVENTS_PATH, start_ms=start_ms)
        past_due = self._fetch_calendar_payload(BLACKBOARD_PAST_DUE_PATH)
        items = [
            _map_blackboard_event(item)
            for item in [*upcoming, *past_due]
            if isinstance(item, dict) and item.get("end")
        ]
        return dedupe_deadlines(items)

    def download_file(self, file_url: str, download_dir: str | Path) -> Path:
        target_dir = Path(download_dir)
        target_dir.mkdir(parents=True, exist_ok=True)

        response = self.client.session.get(
            file_url,
            timeout=self.client.timeout,
            allow_redirects=True,
            verify=self.verify_tls,
        )
        self._debug_response(response)
        response.raise_for_status()

        filename = unquote(posixpath.basename(urlparse(response.url).path))
        if not filename:
            filename = "downloaded_file"

        file_path = target_dir / filename
        file_path.write_bytes(response.content)
        return file_path

    def download_content_files(
        self,
        content_url: str,
        download_dir: str | Path,
    ) -> list[dict[str, str]]:
        downloaded_files: list[dict[str, str]] = []
        for item in self.list_content_files(content_url):
            saved_path = self.download_file(item.url, download_dir=download_dir)
            downloaded_files.append(
                {"name": item.name, "url": item.url, "saved_path": str(saved_path)}
            )
        return downloaded_files

    def list_learning_unit_pages(self, learning_unit_url: str) -> list[dict[str, str]]:
        """Fetch learning-unit page metadata via Blackboard's TOC AJAX endpoint."""

        query = parse_qs(urlparse(learning_unit_url).query)
        course_id = query.get("course_id", [None])[0]
        learning_unit_id = query.get("content_id", [None])[0]
        if not course_id or not learning_unit_id:
            raise ValueError("learning_unit_url must include course_id and content_id.")

        response = self.client.session.post(
            f"{BLACKBOARD_BASE_URL}/webapps/blackboard/execute/learningUnitTocTreeViewGenerator",
            data={
                "initTree": "true",
                "storeScope": "Session",
                "learningUnitId": learning_unit_id,
                "instructorView": "false",
                "course_id": course_id,
            },
            headers={
                "Accept": "text/javascript, text/html, application/xml, text/xml, */*",
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "X-Prototype-Version": "1.7",
                "X-Requested-With": "XMLHttpRequest",
            },
            timeout=self.client.timeout,
            verify=self.verify_tls,
        )
        _ensure_success(response)
        toc = json.loads(response.text)
        page_items: list[dict[str, str]] = []

        def walk(nodes: list[dict[str, Any]]) -> None:
            for node in nodes:
                children = node.get("children") or []
                if children:
                    walk(children)
                if node.get("type") != "NODE":
                    continue

                match = re.search(
                    r"launchLink\(\s*'(?P<path>/webapps/blackboard/execute/displayLearningUnit\?course_id=[^']+&content_id=[^']+)'",
                    node.get("contents", ""),
                )
                if not match:
                    continue
                page_items.append(
                    {
                        "id": str(node.get("id", "")),
                        "title": str(node.get("altText", "")).strip(),
                        "url": f"{BLACKBOARD_BASE_URL}{match.group('path')}",
                    }
                )

        walk(toc.get("children", []))
        return page_items

    def fetch_page_text(
        self,
        url: str,
        *,
        include_raw_html: bool = False,
    ) -> BlackboardTextPage:
        """Fetch a Blackboard page and extract the main readable text."""

        response = self.resolve(url)
        _ensure_success(response)
        return _extract_text_page(
            response.text,
            url=response.url,
            include_raw_html=include_raw_html,
        )

    def fetch_learning_unit_text_pages(
        self,
        learning_unit_url: str,
        *,
        include_raw_html: bool = False,
    ) -> list[BlackboardTextPage]:
        """Return text pages for every node in a Blackboard learning unit."""

        pages = self.list_learning_unit_pages(learning_unit_url)
        if not pages:
            page = self.fetch_page_text(
                learning_unit_url,
                include_raw_html=include_raw_html,
            )
            return [page] if page.text else []

        results: list[BlackboardTextPage] = []
        for page in pages:
            text_page = self.fetch_page_text(
                page["url"],
                include_raw_html=include_raw_html,
            )
            title = text_page.title or page.get("title", "")
            results.append(
                BlackboardTextPage(
                    title=title,
                    url=text_page.url,
                    text=text_page.text,
                    raw_html=text_page.raw_html,
                )
            )
        return results

    def export_learning_unit_as_text(
        self,
        learning_unit_url: str,
        output_path: str | Path,
        *,
        include_urls: bool = True,
    ) -> Path:
        """Export a learning unit to a plain UTF-8 text file."""

        pages = self.fetch_learning_unit_text_pages(learning_unit_url)
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        blocks: list[str] = []
        for index, page in enumerate(pages, start=1):
            blocks.append(f"# {index}. {page.title or 'Untitled'}")
            if include_urls:
                blocks.append(f"URL: {page.url}")
            blocks.append("")
            blocks.append(page.text)
            blocks.append("")
        target.write_text("\n".join(blocks).strip() + "\n", encoding="utf-8")
        return target

    def _fetch_calendar_payload(
        self,
        path: str,
        *,
        start_ms: int | None = None,
    ) -> list[dict[str, Any]]:
        params = {}
        if start_ms is not None:
            params["start"] = start_ms

        response = self.client.session.get(
            f"{BLACKBOARD_BASE_URL}{path}",
            params=params,
            timeout=self.client.timeout,
            verify=self.verify_tls,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Blackboard calendar request failed: {response.status_code}")

        content_type = response.headers.get("Content-Type", "").lower()
        if "json" not in content_type:
            raise RuntimeError("Blackboard session is not authorized for calendar API.")

        payload = response.json()
        if not isinstance(payload, list):
            raise RuntimeError("Unexpected Blackboard calendar payload.")
        return payload

    def _build_course_resource_sections(
        self,
        course_url: str,
    ) -> list[BlackboardResourceSection]:
        sections: list[BlackboardResourceSection] = []
        for label, content_url in self.list_course_homepage_sections(course_url):
            try:
                file_items = self.list_content_files(content_url)
                learning_unit_items = self.list_content_links(
                    content_url,
                    href_keywords=["displayLearningUnit"],
                )
            except Exception:
                log.exception("Skipping Blackboard section %s", label)
                continue

            items = [*file_items, *learning_unit_items]
            if not items:
                continue
            if file_items and learning_unit_items:
                item_kind = "mixed"
            elif file_items:
                item_kind = "file"
            else:
                item_kind = "learning_unit"

            sections.append(
                BlackboardResourceSection(
                    label=label,
                    content_url=content_url,
                    item_kind=item_kind,
                    items=tuple(items),
                )
            )
        return sections

    def _course_from_url(self, course_url: str) -> BlackboardCourse:
        course_id = _query_value(course_url, "id") or course_url
        for course in self.list_courses():
            if course.id == course_id or course.url == course_url:
                return course
        return BlackboardCourse(id=course_id, name=course_id, url=course_url)

    def _debug_response(self, response) -> None:
        if not self.debug:
            return
        content_type = response.headers.get("Content-Type")
        log.debug("request url: %s", getattr(response.request, "url", None))
        log.debug("final url: %s", response.url)
        log.debug("status code: %s", response.status_code)
        log.debug("history: %s", [f"{item.status_code} {item.url}" for item in response.history])
        log.debug("content-type: %s", content_type)
        if content_type and content_type.startswith("text/"):
            log.debug("body preview: %s", response.text[:500])
        else:
            log.debug("body preview(bytes): %r", response.content[:80])


def fetch_blackboard_deadlines(
    client: SKDLoginClient,
    *,
    ensure_session: bool = True,
    verify_tls: bool = True,
) -> list[DeadlineItem]:
    if ensure_session and not client.ensure_logged_in():
        raise RuntimeError("CAS/EAMS session is not available for Blackboard access.")
    bb = BlackboardClient(client, verify_tls=verify_tls)
    bb.resolve(bb.portal_url)
    return bb.fetch_deadlines()


def _map_blackboard_event(item: dict[str, Any]) -> DeadlineItem:
    title = str(item.get("title", "")).strip() or "Untitled"
    course = str(item.get("calendarName", "")).strip() or "Blackboard"
    item_source_id = str(item.get("itemSourceId", "")).strip()
    due = int(datetime.fromisoformat(f"{item['end']}+08:00").timestamp())
    updated_at = int(datetime.now(timezone.utc).timestamp())
    url = (
        f"{BLACKBOARD_BASE_URL}/webapps/calendar/launch/attempt/"
        f"_blackboard.platform.gradebook2.GradableItem-{item_source_id}"
    )
    status = "Attemptable" if bool(item.get("attemptable")) else "Unattemptable"
    stable_key = f"blackboard:{item_source_id}:{due}:{title}"
    return DeadlineItem.build(
        platform="blackboard",
        title=title,
        course=course,
        due=due,
        updated_at=updated_at,
        status=status,
        url=url,
        submitted=False,
        stable_key=stable_key,
        raw=item,
    )


def _ensure_success(response) -> None:
    if response.status_code != 200:
        raise RuntimeError(f"Blackboard request failed: {response.status_code} {response.url}")


def _extract_text_page(
    html: str,
    *,
    url: str,
    include_raw_html: bool = False,
) -> BlackboardTextPage:
    soup = BeautifulSoup(html, "html.parser")
    title_node = soup.select_one("#pageTitleDiv, h1, h2, title")
    title = _normalize_text(title_node.get_text(" ", strip=True) if title_node else "")

    body_node = (
        soup.select_one(".vtbegenerated")
        or soup.select_one("#contentPanel")
        or soup.select_one("#containerdiv")
        or soup.body
    )
    text = body_node.get_text("\n", strip=True) if body_node else soup.get_text("\n", strip=True)
    text = _normalize_multiline_text(text)
    return BlackboardTextPage(
        title=title,
        url=url,
        text=text,
        raw_html=html if include_raw_html else None,
    )


def _query_value(url: str, key: str) -> str | None:
    values = parse_qs(urlparse(url).query).get(key)
    return values[0] if values else None


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _normalize_multiline_text(value: str) -> str:
    lines = [_normalize_text(line) for line in (value or "").splitlines()]
    return "\n".join(line for line in lines if line)
