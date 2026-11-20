"""Unit tests for shared deadline helpers."""

from __future__ import annotations

import pytest

from skd_login_components.deadlines import (
    DeadlineItem,
    dedupe_deadlines,
    filter_deadlines,
    render_deadlines_ics,
)

pytestmark = pytest.mark.extras


def test_deadline_dedupe_filter_and_ics() -> None:
    first = DeadlineItem.build(
        platform="blackboard",
        title="HW 1",
        course="CS 101",
        due=1781971140,
        status="Attemptable",
        url="https://example.test/hw1",
        stable_key="same",
    )
    duplicate = DeadlineItem.build(
        platform="blackboard",
        title="HW 1 changed",
        course="CS 101",
        due=1781971140,
        stable_key="same",
    )
    second = DeadlineItem.build(
        platform="gradescope",
        title="Project",
        course="CS 102",
        due=1782057540,
        status="No Submission",
    )

    deduped = dedupe_deadlines([first, second, duplicate])
    assert len(deduped) == 2
    assert deduped[0].title == "HW 1 changed"

    filtered = filter_deadlines(deduped, platform="gradescope", query="project")
    assert filtered == [second]

    ics = render_deadlines_ics(deduped, calendar_name="DDL")
    assert "BEGIN:VCALENDAR" in ics
    assert "X-WR-CALNAME:DDL" in ics
    assert "SUMMARY:Project" in ics
