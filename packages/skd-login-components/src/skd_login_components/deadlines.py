"""Shared deadline model and small ICS helpers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Literal
from uuid import NAMESPACE_URL, uuid5

DeadlinePlatform = Literal[
    "manual",
    "blackboard",
    "ecourse",
    "gradescope",
    "hydro",
    "unknown",
]


@dataclass(frozen=True)
class DeadlineItem:
    """Normalized assignment/deadline item for agent-facing integrations."""

    id: str
    title: str
    course: str
    due: int
    platform: DeadlinePlatform = "manual"
    updated_at: int | None = None
    status: str | None = None
    url: str | None = None
    submitted: bool = False
    raw: dict | None = None

    @classmethod
    def build(
        cls,
        *,
        platform: DeadlinePlatform,
        title: str,
        course: str,
        due: int | float,
        stable_key: str | None = None,
        updated_at: int | None = None,
        status: str | None = None,
        url: str | None = None,
        submitted: bool = False,
        raw: dict | None = None,
    ) -> "DeadlineItem":
        due_int = int(due)
        key = stable_key or f"{platform}:{course}:{title}:{due_int}"
        return cls(
            id=str(uuid5(NAMESPACE_URL, key)),
            platform=platform,
            title=title.strip() or "Untitled",
            course=course.strip() or platform,
            due=due_int,
            updated_at=updated_at,
            status=status.strip() if isinstance(status, str) and status.strip() else None,
            url=url.strip() if isinstance(url, str) and url.strip() else None,
            submitted=submitted,
            raw=raw,
        )

    def asdict(self) -> dict:
        return {
            "id": self.id,
            "platform": self.platform,
            "title": self.title,
            "course": self.course,
            "due": self.due,
            "updated_at": self.updated_at,
            "status": self.status,
            "url": self.url,
            "submitted": self.submitted,
            "raw": self.raw,
        }


def dedupe_deadlines(items: Iterable[DeadlineItem]) -> list[DeadlineItem]:
    """Dedupe by stable id and return items sorted by due time."""

    deduped: dict[str, DeadlineItem] = {}
    for item in items:
        deduped[item.id] = item
    return sorted(deduped.values(), key=lambda item: (item.due, item.platform, item.title))


def filter_deadlines(
    items: Iterable[DeadlineItem],
    *,
    query: str | None = None,
    platform: str | None = None,
    status: str | None = None,
    submitted: bool | None = None,
    updated_after: int | None = None,
) -> list[DeadlineItem]:
    """Apply the common filters used by the Better-SKD DDL module."""

    result = list(items)
    query_text = (query or "").strip().lower()
    platform_text = (platform or "").strip().lower()
    status_text = (status or "").strip().lower()

    if query_text:
        result = [
            item
            for item in result
            if query_text in item.title.lower()
            or query_text in item.course.lower()
            or query_text in item.platform.lower()
            or query_text in (item.status or "").lower()
        ]
    if platform_text:
        result = [item for item in result if item.platform.lower() == platform_text]
    if status_text:
        result = [item for item in result if status_text in (item.status or "").lower()]
    if submitted is not None:
        result = [item for item in result if item.submitted is submitted]
    if updated_after is not None:
        result = [
            item
            for item in result
            if int(item.updated_at or item.due) > updated_after
        ]
    return sorted(result, key=lambda item: (item.due, item.id))


def render_deadlines_ics(
    items: Iterable[DeadlineItem],
    *,
    calendar_name: str = "ShanghaiTech Deadlines",
    prodid: str = "-//skd-login//Deadlines//EN",
) -> str:
    """Render normalized deadlines as a minimal VCALENDAR string."""

    runtime = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{prodid}",
        f"X-WR-CALNAME:{_escape_ics_text(calendar_name)}",
    ]
    for item in dedupe_deadlines(items):
        due = datetime.fromtimestamp(item.due, tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        description = f"{item.course} | {item.platform}"
        if item.status:
            description = f"{description} | {item.status}"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{item.id}@skd-login",
                f"DTSTAMP:{runtime}",
                f"DTSTART:{due}",
                f"SUMMARY:{_escape_ics_text(item.title)}",
                f"DESCRIPTION:{_escape_ics_text(description)}",
                f"URL:{_escape_ics_text(item.url or '')}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)


def _escape_ics_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )
