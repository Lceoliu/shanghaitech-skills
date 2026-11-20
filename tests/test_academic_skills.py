"""Focused tests for the academic overview and course hub skill scripts."""

from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest

from skd_login_components.curriculum import (
    PlanCompletionItem,
    PlanCompletionSnapshot,
    PlanCompletionSummary,
)
from skd_login_components.deadlines import DeadlineItem

pytestmark = pytest.mark.extras

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str, relative_path: str):
    path = ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load script: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ACADEMIC = _load_script(
    "export_academic_overview",
    "agent/skills/skd-academic-overview/scripts/export_academic_overview.py",
)
COURSE_HUB = _load_script(
    "export_course_hub",
    "agent/skills/skd-course-hub/scripts/export_course_hub.py",
)


def test_filter_deadlines_window() -> None:
    start = datetime(2026, 8, 29, tzinfo=timezone.utc)
    lower = int(start.timestamp())
    items = [
        DeadlineItem.build(
            platform="blackboard",
            title="Inside",
            course="CS181",
            due=lower + 60,
        ),
        DeadlineItem.build(
            platform="blackboard",
            title="Outside",
            course="CS181",
            due=lower + 9 * 86400,
        ),
    ]

    result = ACADEMIC.filter_deadlines_window(items, start=start, days=7)

    assert [item.title for item in result] == ["Inside"]


def test_actionable_incomplete_requirements_suppresses_unused_or_branches() -> None:
    parent = PlanCompletionItem(
        id="parent",
        kind="requirement",
        row_index=1,
        parent_id=None,
        depth=0,
        path=("专业方向必修",),
        label="专业方向必修",
        rule="所有子项至少一项满足要求",
        passed=True,
    )
    unused = PlanCompletionItem(
        id="unused",
        kind="requirement",
        row_index=2,
        parent_id="parent",
        depth=1,
        path=("专业方向必修", "机器人方向"),
        label="机器人方向",
        passed=False,
    )
    required = PlanCompletionItem(
        id="required",
        kind="requirement",
        row_index=3,
        parent_id=None,
        depth=0,
        path=("任意选修",),
        label="任意选修",
        passed=False,
    )
    snapshot = PlanCompletionSnapshot(
        fetched_at=1,
        source_url="x",
        summary=PlanCompletionSummary(),
        item_count=3,
        requirement_count=3,
        course_count=0,
        items=(parent, unused, required),
        requirements=(parent, unused, required),
        courses=(),
    )

    result = ACADEMIC.select_actionable_incomplete_requirements(snapshot)

    assert [item.id for item in result] == ["required"]


def test_select_course_identity_prefers_exact_code() -> None:
    candidates = [
        {"course_code": "CS181", "course_name": "人工智能I"},
        {"course_code": "CS182", "course_name": "机器学习引论"},
    ]

    selected = COURSE_HUB.select_course_identity("cs181", candidates)

    assert selected["course_code"] == "CS181"


def test_select_course_identity_rejects_ambiguous_name() -> None:
    candidates = [
        {"course_code": "CS100", "course_name": "计算机导论A"},
        {"course_code": "SI100", "course_name": "计算机导论B"},
    ]

    with pytest.raises(RuntimeError, match="ambiguous"):
        COURSE_HUB.select_course_identity("计算机导论", candidates)


def test_matches_identity_uses_code_before_name_variants() -> None:
    assert COURSE_HUB.matches_identity("CS181", "人工智能I", "cs181", "AI I")
    assert COURSE_HUB.matches_identity(None, "人工智能I", None, "人工智能I")
    assert not COURSE_HUB.matches_identity("CS181", "人工智能I", "CS182", "机器学习引论")
