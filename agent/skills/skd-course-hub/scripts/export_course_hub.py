"""Export a course-centered view across ShanghaiTech undergraduate systems."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable

from skd_login.core import SKDLoginClient
from skd_login_components.blackboard import BlackboardClient, BlackboardCourse
from skd_login_components.course import fetch_course_exams, fetch_course_timetable
from skd_login_components.curriculum import (
    PlanCompletionSnapshot,
    TrainingPlanSnapshot,
    fetch_plan_completion,
    fetch_training_plan,
)
from skd_login_components.deadlines import DeadlineItem


def main() -> int:
    parser = argparse.ArgumentParser()
    entry = parser.add_mutually_exclusive_group(required=True)
    entry.add_argument("--course-query")
    entry.add_argument("--saved-hub", type=Path, help="Read a previously saved Course Hub JSON without signing in")
    parser.add_argument("--coursebench-json", type=Path, help="CourseBench search output")
    parser.add_argument("--itechx-json", type=Path, help="iTechX lookup output")
    parser.add_argument("--credential-path")
    parser.add_argument("--session-state")
    parser.add_argument("--output-dir", default="output/course-hub")
    parser.add_argument("--include-blackboard", action="store_true")
    parser.add_argument("--no-save-session", action="store_true")
    args = parser.parse_args()
    provided = {}
    for name, path in (("coursebench", args.coursebench_json), ("itechx", args.itechx_json)):
        if path:
            try:
                provided[name] = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as error:
                parser.error(f"{name} snapshot: {error}")
    if args.saved_hub:
        try:
            payload = json.loads(args.saved_hub.read_text(encoding="utf-8-sig"))
            identity = payload["identity"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(f"saved course hub: {error}")
        sources = match_public_sources(identity.get("course_code"), provided)
        print(json.dumps({"identity": identity, "public_course_sources": sources}, ensure_ascii=False, indent=2))
        return 0

    session_state = Path(
        args.session_state
        or Path(tempfile.gettempdir()) / "skd_login_course_hub.session.json"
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

        plan = fetch_training_plan(client, ensure_session=False)
        completion = fetch_plan_completion(client, ensure_session=False)
        timetable = fetch_course_timetable(client, ensure_session=False)
        exams = fetch_course_exams(client, ensure_session=False)

        blackboard_courses: list[BlackboardCourse] = []
        deadlines: list[DeadlineItem] = []
        if args.include_blackboard:
            blackboard = BlackboardClient(client)
            blackboard_courses = blackboard.list_courses()
            deadlines = blackboard.fetch_deadlines()

        candidates = collect_course_identities(
            plan=plan,
            completion=completion,
            timetable_entries=timetable.entries,
            exam_items=exams.items,
        )
        identity = select_course_identity(args.course_query, candidates)
        payload = build_course_hub_payload(
            query=args.course_query,
            identity=identity,
            plan=plan,
            completion=completion,
            timetable_entries=timetable.entries,
            exam_items=exams.items,
            blackboard_courses=blackboard_courses,
            deadlines=deadlines,
        )

        if provided:
            payload["public_course_sources"] = match_public_sources(identity.get("course_code"), provided)

        output_dir = Path(args.output_dir) / slugify(
            identity.get("course_code") or identity["course_name"]
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        hub_path = output_dir / "course-hub.json"
        hub_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        summary_path = output_dir / "summary.txt"
        summary_path.write_text(render_summary(payload), encoding="utf-8")
        metadata_path = output_dir / "metadata.json"
        metadata_path.write_text(
            json.dumps(
                {
                    "course_query": args.course_query,
                    "identity": identity,
                    "blackboard_included": args.include_blackboard,
                    "course_hub_path": str(hub_path.resolve()),
                    "summary_path": str(summary_path.resolve()),
                    "session_state_path": str(session_state),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(
            json.dumps(
                {
                    "ok": True,
                    "identity": identity,
                    "course_hub_path": str(hub_path.resolve()),
                    "summary_path": str(summary_path.resolve()),
                    "metadata_path": str(metadata_path.resolve()),
                },
                ensure_ascii=False,
            )
        )
        return 0
    finally:
        client.close()


def collect_course_identities(
    *,
    plan: TrainingPlanSnapshot,
    completion: PlanCompletionSnapshot,
    timetable_entries: Iterable[Any],
    exam_items: Iterable[Any],
) -> list[dict[str, str | None]]:
    identities: dict[tuple[str, str], dict[str, str | None]] = {}

    def add(code: str | None, name: str | None) -> None:
        clean_code = (code or "").strip()
        clean_name = (name or "").strip()
        if not clean_code and not clean_name:
            return
        key = (normalize(clean_code), normalize(clean_name))
        identities[key] = {
            "course_code": clean_code or None,
            "course_name": clean_name or clean_code,
        }

    for item in plan.courses:
        add(item.course_code, item.course_name)
    for item in completion.courses:
        add(item.course_code, item.course_name)
    for item in timetable_entries:
        add(item.course_code, item.course_name)
    for item in exam_items:
        add(None, item.course_name)
    return list(identities.values())


def select_course_identity(
    query: str,
    candidates: Iterable[dict[str, str | None]],
) -> dict[str, str | None]:
    scored = [
        (course_match_score(query, item.get("course_code"), item.get("course_name")), item)
        for item in candidates
    ]
    scored = [item for item in scored if item[0] > 0]
    if not scored:
        raise RuntimeError(f"No course matched query: {query!r}")
    scored.sort(
        key=lambda pair: (
            pair[0],
            normalize(pair[1].get("course_code") or ""),
            normalize(pair[1].get("course_name") or ""),
        ),
        reverse=True,
    )
    top_score = scored[0][0]
    tied = [item for score, item in scored if score == top_score]
    distinct = {
        (normalize(item.get("course_code") or ""), normalize(item.get("course_name") or ""))
        for item in tied
    }
    if len(distinct) > 1:
        choices = [
            {
                "course_code": item.get("course_code"),
                "course_name": item.get("course_name"),
            }
            for item in tied[:12]
        ]
        raise RuntimeError(
            "Course query is ambiguous. Use a course code or a more specific name: "
            + json.dumps(choices, ensure_ascii=False)
        )
    return scored[0][1]


def build_course_hub_payload(
    *,
    query: str,
    identity: dict[str, str | None],
    plan: TrainingPlanSnapshot,
    completion: PlanCompletionSnapshot,
    timetable_entries: Iterable[Any],
    exam_items: Iterable[Any],
    blackboard_courses: Iterable[BlackboardCourse],
    deadlines: Iterable[DeadlineItem],
) -> dict[str, Any]:
    code = identity.get("course_code")
    name = identity.get("course_name")
    plan_matches = [item for item in plan.courses if matches_identity(code, name, item.course_code, item.course_name)]
    completion_matches = [
        item
        for item in completion.courses
        if matches_identity(code, name, item.course_code, item.course_name)
    ]
    timetable_matches = [
        item
        for item in timetable_entries
        if matches_identity(code, name, item.course_code, item.course_name)
    ]
    exam_matches = [
        item
        for item in exam_items
        if matches_identity(code, name, None, item.course_name)
    ]
    blackboard_matches = [
        item
        for item in blackboard_courses
        if course_match_score(" ".join(filter(None, (code, name, query))), item.id, item.name) > 0
    ]
    deadline_matches = [
        item
        for item in deadlines
        if course_match_score(" ".join(filter(None, (code, name, query))), None, item.course) > 0
    ]
    return {
        "query": query,
        "identity": identity,
        "training_plan": [asdict(item) for item in plan_matches],
        "plan_completion": [asdict(item) for item in completion_matches],
        "timetable": [asdict(item) for item in timetable_matches],
        "exams": [asdict(item) for item in exam_matches],
        "blackboard_courses": [asdict(item) for item in blackboard_matches],
        "deadlines": [item.asdict() for item in deadline_matches],
        "counts": {
            "training_plan": len(plan_matches),
            "plan_completion": len(completion_matches),
            "timetable": len(timetable_matches),
            "exams": len(exam_matches),
            "blackboard_courses": len(blackboard_matches),
            "deadlines": len(deadline_matches),
        },
    }


def matches_identity(
    canonical_code: str | None,
    canonical_name: str | None,
    candidate_code: str | None,
    candidate_name: str | None,
) -> bool:
    if canonical_code and candidate_code and normalize(canonical_code) == normalize(candidate_code):
        return True
    if canonical_name and candidate_name and normalize(canonical_name) == normalize(candidate_name):
        return True
    return False


def course_match_score(query: str, course_code: str | None, course_name: str | None) -> int:
    query_text = normalize(query)
    code_text = normalize(course_code or "")
    name_text = normalize(course_name or "")
    if not query_text:
        return 0
    if code_text and query_text == code_text:
        return 1000
    if name_text and query_text == name_text:
        return 950
    if code_text and query_text in code_text:
        return 800
    if name_text and query_text in name_text:
        return 700
    if code_text and code_text in query_text:
        return 650
    if name_text and name_text in query_text:
        return 600
    tokens = [normalize(token) for token in re.findall(r"[\w\u4e00-\u9fff]+", query) if normalize(token)]
    if not tokens:
        return 0
    haystack = f"{code_text} {name_text}"
    matched = sum(1 for token in tokens if token in haystack)
    return matched * 50 if matched else 0


def link_code(value: str | None) -> str:
    # Better-SKD's course-code token convention preserves suffixes such as CS100A
    # but ignores class section tails such as the .01 in CS100.01.
    match = re.search(r"[A-Z]{2,}\d+[A-Z]*", (value or "").replace(" ", "").upper())
    return match.group(0) if match else ""


def match_public_sources(course_code: str | None, snapshots: dict) -> dict:
    code = link_code(course_code)
    results = {}
    for name, data in snapshots.items():
        if not code:
            results[name] = {"status": "course_code_missing"}
            continue
        if name == "coursebench":
            rows = data.get("courses") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                results[name] = {"status": "invalid_snapshot"}
                continue
            exact = [
                {key: row[key] for key in ("code", "name", "url", "review_count") if key in row}
                for row in rows if isinstance(row, dict) and link_code(row.get("code")) == code
            ]
            results[name] = {"status": "matched" if exact else "no_exact_match", "courses": exact}
        elif name == "itechx":
            if not isinstance(data, dict) or data.get("status") != "ok":
                results[name] = {"status": "unusable_snapshot"}
            elif link_code(data.get("code")) != code:
                results[name] = {"status": "no_exact_match"}
            else:
                results[name] = {
                    "status": "matched", **{key: data[key] for key in ("code", "course_url", "term", "resources") if key in data}
                }
    return results


def render_summary(payload: dict[str, Any]) -> str:
    identity = payload["identity"]
    lines = [
        "# ShanghaiTech Course Hub",
        "",
        f"- Course code: {identity.get('course_code') or '-'}",
        f"- Course name: {identity.get('course_name') or '-'}",
        "",
        "## Source Counts",
    ]
    for key, value in payload["counts"].items():
        lines.append(f"- {key}: {value}")
    plan_rows = payload["training_plan"]
    if plan_rows:
        lines.extend(["", "## Training Plan Placement"])
        for item in plan_rows:
            groups = " > ".join(item["group_path"])
            terms = ", ".join(str(value) for value in item["recommended_terms"]) or "-"
            lines.append(
                f"- {groups}; credits={item['credits']}; terms={terms}; required={item['required']}"
            )
    completion_rows = payload["plan_completion"]
    if completion_rows:
        lines.extend(["", "## Official Completion Placement"])
        for item in completion_rows:
            lines.append(
                f"- {' > '.join(item['path'])}; passed={item['passed']}; grade={item['grade'] or '-'}"
            )
    sources = payload.get("public_course_sources")
    if sources:
        lines.extend(["", "## Public Course Sources"])
        for name, result in sources.items():
            lines.append(f"- {name}: {result['status']}")
            if result.get("course_url"):
                lines.append(f"  - {result['course_url']}")
            for course in result.get("courses", []):
                if course.get("url"):
                    lines.append(f"  - {course['url']}")
    return "\n".join(lines).rstrip() + "\n"


def normalize(value: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", value.casefold())


def slugify(value: str) -> str:
    slug = re.sub(r"[^0-9A-Za-z._-]+", "-", value.strip()).strip("-._")
    return slug or "course"


if __name__ == "__main__":
    raise SystemExit(main())
