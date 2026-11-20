"""Gradescope helper client adapted from Better-SKD/NextDDL."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .deadlines import DeadlineItem, dedupe_deadlines

log = logging.getLogger(__name__)

GRADESCOPE_BASE_URL = "https://www.gradescope.com"
GRADESCOPE_LOGIN_URL = f"{GRADESCOPE_BASE_URL}/login"
ROLE_HEADING = {
    "student": "Student Courses",
    "instructor": "Instructor Courses",
}


class Role(Enum):
    STUDENT = "student"
    INSTRUCTOR = "instructor"


@dataclass(frozen=True)
class GradescopeCourse:
    course_id: int
    url: str
    role: str
    term: str
    short_name: str
    full_name: str

    def get_url(self) -> str:
        return urljoin(GRADESCOPE_BASE_URL, self.url)


@dataclass(frozen=True)
class GradescopeAssignment:
    title: str
    url: str
    status: str
    due_dates: tuple[int, ...] = ()
    release_date: str | None = None
    late_status: str | None = None
    remaining: str | None = None

    def get_url(self) -> str:
        return urljoin(GRADESCOPE_BASE_URL, self.url)


class GradescopeError(Exception):
    pass


class GradescopeLoginError(GradescopeError):
    pass


class GradescopeNotLoggedInError(GradescopeError):
    pass


class GradescopeResponseError(GradescopeError):
    pass


class GradescopeClient:
    """Requests-based Gradescope reader for courses, assignments, and DDLs."""

    def __init__(
        self,
        username: str | None = None,
        password: str | None = None,
        *,
        auto_login: bool = True,
        timeout: float = 15.0,
        session: requests.Session | None = None,
    ) -> None:
        self.session = session or requests.Session()
        self.username = username
        self.password = password
        self.timeout = timeout
        self.logged_in = False
        if auto_login and username is not None and password is not None:
            self.login()

    def login(
        self,
        username: str | None = None,
        password: str | None = None,
    ) -> bool:
        if username is not None:
            self.username = username
        if password is not None:
            self.password = password
        if self.username is None or self.password is None:
            raise TypeError("username and password cannot be None.")

        response = self.session.get(GRADESCOPE_BASE_URL, timeout=self.timeout)
        self._response_check(response)
        soup = BeautifulSoup(response.text, "html.parser")
        token_input = soup.find("input", attrs={"name": "authenticity_token"})
        authenticity_token = token_input.get("value") if token_input else ""

        data = {
            "authenticity_token": authenticity_token,
            "session[email]": self.username,
            "session[password]": self.password,
            "session[remember_me]": 0,
            "commit": "Log In",
            "session[remember_me_sso]": 0,
        }
        response = self.session.post(
            GRADESCOPE_LOGIN_URL,
            data=data,
            timeout=self.timeout,
        )
        self._response_check(response)

        if "account" in response.url:
            self.logged_in = True
            return True
        if "login" in response.url:
            self.logged_in = False
            return False
        self.logged_in = False
        raise GradescopeLoginError("Unknown Gradescope login return URL.")

    def list_courses(self, role: Role = Role.STUDENT) -> list[GradescopeCourse]:
        if not self.logged_in:
            raise GradescopeNotLoggedInError("Not logged in.")

        response = self.session.get(GRADESCOPE_BASE_URL, timeout=self.timeout)
        self._response_check(response)
        soup = BeautifulSoup(response.text, "html.parser")
        role_name = ROLE_HEADING[role.value]

        courses: list[GradescopeCourse] = []
        current_heading = soup.find(["h1", "h2"], string=role_name)
        if current_heading:
            course_lists = current_heading.find_next_sibling("div", class_="courseList")
            if course_lists is None:
                raise GradescopeResponseError(f"Course list not found for role: {role.value}")
            courses.extend(self._parse_course_lists(course_lists, role.value))
        else:
            for course_list in soup.find_all("div", class_="courseList"):
                courses.extend(self._parse_course_lists(course_list, role.value))
        return courses

    def list_assignments(
        self,
        course: GradescopeCourse,
    ) -> list[GradescopeAssignment]:
        if not self.logged_in:
            raise GradescopeNotLoggedInError("Not logged in.")

        response = self.session.get(course.get_url(), timeout=self.timeout)
        self._response_check(response)
        soup = BeautifulSoup(response.text, "html.parser")
        tables = soup.find_all("table")
        if not tables:
            return []
        tbody = tables[0].find("tbody")
        if not tbody:
            return []

        assignments: list[GradescopeAssignment] = []
        for row in tbody.find_all("tr"):
            header = row.find("th")
            cells = row.find_all("td")
            if not cells or len(cells) < 2:
                continue

            title = header.get_text(strip=True) if header else ""
            url = course.get_url()
            link = header.find("a", href=True) if header else None
            if link is not None:
                url = urljoin(GRADESCOPE_BASE_URL, link["href"])
            status = cells[0].get_text(strip=True)
            late_status = _text_or_none(cells[1].find("span", class_="submissionTimeChart--lateStatus"))
            remaining = _text_or_none(cells[1].find("span", class_="submissionTimeChart--timeRemaining"))
            release_date_tag = cells[1].find("time", class_="submissionTimeChart--releaseDate")
            release_date = release_date_tag.get("datetime") if release_date_tag else None
            due_dates = tuple(
                due
                for due in (
                    _parse_gradescope_timestamp(tag.get("datetime"))
                    for tag in cells[1].find_all("time", class_="submissionTimeChart--dueDate")
                )
                if due is not None
            )
            assignments.append(
                GradescopeAssignment(
                    title=title,
                    url=url,
                    status=status,
                    release_date=release_date,
                    due_dates=due_dates,
                    late_status=late_status,
                    remaining=remaining,
                )
            )
        return assignments

    def fetch_deadlines(self, role: Role = Role.STUDENT) -> list[DeadlineItem]:
        items: list[DeadlineItem] = []
        updated_at = int(datetime.now(timezone.utc).timestamp())
        for course in self.list_courses(role=role):
            for assignment in self.list_assignments(course):
                if not assignment.due_dates:
                    continue
                due = int(assignment.due_dates[0])
                stable_key = f"gradescope:{course.course_id}:{assignment.title}:{due}"
                status = assignment.status.strip() or None
                items.append(
                    DeadlineItem.build(
                        platform="gradescope",
                        title=assignment.title or "Untitled",
                        course=course.full_name or course.short_name,
                        due=due,
                        updated_at=updated_at,
                        status=status,
                        url=assignment.get_url(),
                        submitted=bool(status and status != "No Submission"),
                        stable_key=stable_key,
                        raw={
                            "course_id": course.course_id,
                            "term": course.term,
                            "short_name": course.short_name,
                            "assignment": assignment,
                        },
                    )
                )
        return dedupe_deadlines(items)

    def close(self) -> None:
        self.session.close()

    def _parse_course_lists(self, root, role: str) -> list[GradescopeCourse]:
        courses: list[GradescopeCourse] = []
        for term in root.find_all(class_="courseList--term"):
            term_name = term.get_text(strip=True)
            courses_container = term.find_next_sibling(class_="courseList--coursesForTerm")
            if not courses_container:
                continue
            for course in courses_container.find_all(class_="courseBox"):
                if course.name != "a":
                    continue
                href = course.get("href", "")
                short = course.find(class_="courseBox--shortname")
                full = course.find(class_="courseBox--name")
                courses.append(
                    GradescopeCourse(
                        course_id=_parse_int(href.split("/")[-1]),
                        url=href,
                        role=role,
                        term=term_name,
                        short_name=short.get_text(strip=True) if short else "",
                        full_name=full.get_text(strip=True) if full else "",
                    )
                )
        return courses

    @staticmethod
    def _response_check(response: requests.Response) -> bool:
        if response.status_code == 200:
            return True
        raise GradescopeResponseError(
            f"Failed to fetch webpage. Status code: {response.status_code}. URL: {response.url}"
        )


def validate_gradescope_credentials(
    username: str,
    password: str,
    *,
    timeout: float = 15.0,
) -> int:
    client = GradescopeClient(auto_login=False, timeout=timeout)
    try:
        if not client.login(username=username, password=password):
            raise GradescopeLoginError("Invalid Gradescope email or password.")
        return len(client.list_courses(role=Role.STUDENT))
    finally:
        client.close()


def fetch_gradescope_deadlines(
    username: str,
    password: str,
    *,
    timeout: float = 15.0,
) -> list[DeadlineItem]:
    client = GradescopeClient(username, password, timeout=timeout)
    try:
        return client.fetch_deadlines(role=Role.STUDENT)
    finally:
        client.close()


def _parse_gradescope_timestamp(value: str | None) -> int | None:
    if not value:
        return None
    for pattern in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%dT%H:%M"):
        try:
            parsed = datetime.strptime(str(value), pattern)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return int(parsed.timestamp())
        except ValueError:
            continue
    return None


def _parse_int(text: str) -> int:
    return int("".join(re.findall(r"\d", text)))


def _text_or_none(node) -> str | None:
    if node is None:
        return None
    text = node.get_text(strip=True)
    return text or None
