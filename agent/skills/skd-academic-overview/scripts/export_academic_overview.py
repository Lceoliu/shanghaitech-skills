"""Export a read-only undergraduate academic overview from ShanghaiTech systems."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from skd_login.core import SKDLoginClient
from skd_login_components.blackboard import fetch_blackboard_deadlines
from skd_login_components.course import fetch_course_exams, fetch_course_timetable
from skd_login_components.curriculum import (
    PlanCompletionSnapshot,
    TrainingPlanSnapshot,
    fetch_plan_completion,
    fetch_training_plan,
)
from skd_login_components.deadlines import DeadlineItem, dedupe_deadlines


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--view", choices=("plan", "progress", "overview"), default="overview")
    parser.add_argument("--credential-path")
    parser.add_argument("--session-state")
    parser.add_argument("--output-dir", default="output/academic-overview")
    parser.add_argument("--date", dest="target_date", help="Local date in YYYY-MM-DD format")
    parser.add_argument("--week-number", type=int)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--include-blackboard-deadlines", action="store_true")
    parser.add_argument("--no-save-session", action="store_true")
    args = parser.parse_args()

    if args.days < 1:
        parser.error("--days must be positive")
    if args.week_number is not None and args.week_number < 1:
        parser.error("--week-number must be positive")

    session_state = Path(
        args.session_state
        or Path(tempfile.gettempdir()) / "skd_login_academic.session.json"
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

        output_dir = Path(args.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        generated_at = datetime.now(timezone.utc)
        paths: dict[str, str] = {}
        plan: TrainingPlanSnapshot | None = None
        completion: PlanCompletionSnapshot | None = None
        timetable = None
        exams = None
        deadlines: list[DeadlineItem] = []

        if args.view in {"plan", "overview"}:
            plan = fetch_training_plan(client, ensure_session=False)
            paths["training_plan"] = write_json(
                output_dir / "training-plan.json",
                asdict(plan),
            )
        if args.view in {"progress", "overview"}:
            completion = fetch_plan_completion(client, ensure_session=False)
            paths["plan_completion"] = write_json(
                output_dir / "plan-completion.json",
                asdict(completion),
            )
        if args.view == "overview":
            timetable = fetch_course_timetable(client, ensure_session=False)
            exams = fetch_course_exams(client, ensure_session=False)
            paths["timetable"] = write_json(output_dir / "timetable.json", asdict(timetable))
            paths["exams"] = write_json(output_dir / "exams.json", asdict(exams))
            if args.include_blackboard_deadlines:
                deadlines = dedupe_deadlines(
                    fetch_blackboard_deadlines(client, ensure_session=False)
                )
                paths["deadlines"] = write_json(
                    output_dir / "deadlines.json",
                    [item.asdict() for item in deadlines],
                )

        target_date = date.fromisoformat(args.target_date) if args.target_date else date.today()
        weekday_courses = []
        if timetable is not None:
            weekday_courses = [
                asdict(entry)
                for entry in timetable.entries
                if entry.weekday == target_date.isoweekday()
                and (
                    args.week_number is None
                    or args.week_number in entry.valid_weeks
                )
            ]
            paths["target_date_courses"] = write_json(
                output_dir / "target-date-courses.json",
                weekday_courses,
            )

        upcoming = filter_deadlines_window(
            deadlines,
            start=generated_at,
            days=args.days,
        )
        summary = render_summary(
            plan=plan,
            completion=completion,
            timetable_entry_count=timetable.entry_count if timetable else None,
            exam_count=exams.item_count if exams else None,
            target_date=target_date,
            week_number=args.week_number,
            weekday_courses=weekday_courses,
            upcoming_deadlines=upcoming,
        )
        summary_path = output_dir / "summary.txt"
        summary_path.write_text(summary, encoding="utf-8")
        paths["summary"] = str(summary_path.resolve())

        metadata = {
            "generated_at": generated_at.isoformat(),
            "view": args.view,
            "target_date": target_date.isoformat(),
            "week_number": args.week_number,
            "deadline_window_days": args.days,
            "blackboard_deadlines_included": args.include_blackboard_deadlines,
            "paths": paths,
            "session_state_path": str(session_state),
        }
        metadata_path = output_dir / "metadata.json"
        metadata_path.write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            json.dumps(
                {
                    "ok": True,
                    "view": args.view,
                    "summary_path": str(summary_path.resolve()),
                    "metadata_path": str(metadata_path.resolve()),
                    "paths": paths,
                },
                ensure_ascii=False,
            )
        )
        return 0
    finally:
        client.close()


def write_json(path: Path, payload: Any) -> str:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return str(path.resolve())


def filter_deadlines_window(
    deadlines: list[DeadlineItem],
    *,
    start: datetime,
    days: int,
) -> list[DeadlineItem]:
    lower = int(start.timestamp())
    upper = int((start + timedelta(days=days)).timestamp())
    return [item for item in deadlines if lower <= item.due < upper]


def render_summary(
    *,
    plan: TrainingPlanSnapshot | None,
    completion: PlanCompletionSnapshot | None,
    timetable_entry_count: int | None,
    exam_count: int | None,
    target_date: date,
    week_number: int | None,
    weekday_courses: list[dict[str, Any]],
    upcoming_deadlines: list[DeadlineItem],
) -> str:
    lines = ["# ShanghaiTech Undergraduate Academic Overview", ""]
    if plan:
        identity = plan.identity
        lines.extend(
            [
                "## Training Plan",
                f"- Level: {identity.education_level or '-'}",
                f"- Department: {identity.department or '-'}",
                f"- Major: {identity.major or '-'}",
                f"- Version: {identity.version or '-'}",
                f"- Courses: {plan.course_count}",
                f"- Substitutions: {len(plan.substitutions)}",
                "",
            ]
        )
    if completion:
        summary = completion.summary
        incomplete = select_actionable_incomplete_requirements(completion)
        lines.extend(
            [
                "## Official Plan Completion",
                "- Credits (required/completed/earned): "
                f"{format_number(summary.required_credits)}/"
                f"{format_number(summary.completed_credits)}/"
                f"{format_number(summary.earned_credits)}",
                f"- Audit result: {summary.audit_result or '-'}",
                f"- Actionable incomplete requirement nodes: {len(incomplete)}",
            ]
        )
        for item in incomplete[:20]:
            detail = item.status or "not passed"
            lines.append(f"  - {' > '.join(item.path)}: {detail}")
        lines.append("")
    if timetable_entry_count is not None:
        lines.extend(
            [
                "## Schedule",
                f"- Timetable entries: {timetable_entry_count}",
                f"- Target date: {target_date.isoformat()}",
                f"- Week number filter: {week_number if week_number is not None else 'not applied'}",
                f"- Matching weekday entries: {len(weekday_courses)}",
            ]
        )
        for item in weekday_courses:
            lines.append(
                f"  - {item['time_label']} {item['course_name']} @ {item['room_name']}"
            )
        lines.append("")
    if exam_count is not None:
        lines.extend(["## Exams", f"- Published exam items: {exam_count}", ""])
    if upcoming_deadlines:
        lines.extend(["## Upcoming Deadlines"])
        for item in upcoming_deadlines:
            due = datetime.fromtimestamp(item.due, tz=timezone.utc).isoformat()
            lines.append(f"- {due} | {item.course} | {item.title} | {item.platform}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def select_actionable_incomplete_requirements(
    completion: PlanCompletionSnapshot,
) -> list[Any]:
    by_id = {item.id: item for item in completion.requirements}
    result = []
    for item in completion.requirements:
        if item.passed is not False:
            continue
        parent = by_id.get(item.parent_id or "")
        suppressed = False
        while parent is not None:
            if parent.passed is True and parent.rule and "至少一项" in parent.rule:
                suppressed = True
                break
            parent = by_id.get(parent.parent_id or "")
        if not suppressed:
            result.append(item)
    return result


def format_number(value: float | None) -> str:
    if value is None:
        return "-"
    return str(int(value)) if value.is_integer() else str(value)


if __name__ == "__main__":
    raise SystemExit(main())
