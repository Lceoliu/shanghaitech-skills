"""JSON CLI for ecourse; preparation is offline, writes require explicit flags."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from skd_login.core import SKDLoginClient
from .ecourse import (
    EcourseClient,
    homework_proposal,
    quiz_proposal,
    snapshot_changes,
    summarize_watch_changes,
    require_confirmation,
)


def read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_result(data: Any, output: str | None) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if output:
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
        print(json.dumps({"output": str(path.resolve())}, ensure_ascii=False))
    else:
        print(text)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="ShanghaiTech ecourse student operations")
    result.add_argument("--credential-path", default=os.environ.get("SKD_CREDENTIAL_PATH"))
    result.add_argument("--session-state", default="output/ecourse.session.json")
    result.add_argument("--output", help="Private UTF-8 JSON output (place before the subcommand).")
    sub = result.add_subparsers(dest="command", required=True)
    sub.add_parser("login")
    courses = sub.add_parser("courses")
    courses.add_argument("--query")
    courses.add_argument("--semester")
    for name in ["course", "homework", "quizzes"]:
        sub.add_parser(name).add_argument("--course-id", type=int, required=True)
    activity = sub.add_parser("activity")
    activity.add_argument("--activity-id", type=int, required=True)
    records = sub.add_parser("homework-records")
    records.add_argument("--activity-id", type=int, required=True)
    records.add_argument("--group-id", type=int)
    quiz = sub.add_parser("quiz")
    quiz.add_argument("--exam-id", type=int, required=True)
    quiz.add_argument("--include-storage", action="store_true")
    scan = sub.add_parser("scan")
    scan.add_argument("--course-id", type=int, action="append")
    scan.add_argument("--query")
    scan.add_argument("--semester")
    scan.add_argument("--include-submitted", action="store_true")
    scan.add_argument("--previous", help="Previous snapshot for semantic change detection.")
    scan.add_argument("--changes-output")
    members = sub.add_parser("members", help="List course classmates, TAs, and instructors with emails.")
    m_target = members.add_mutually_exclusive_group(required=True)
    m_target.add_argument("--course-id", type=int)
    m_target.add_argument("--course-query")
    members.add_argument("--semester")
    members.add_argument("--role", choices=("all", "student", "instructor", "instructor_assistant"), default="all")
    watch = sub.add_parser("watch", help="Read-only monitor comparing current quizzes/homework/bulletins against a state file.")
    watch.add_argument("--course-id", type=int, action="append")
    watch.add_argument("--query")
    watch.add_argument("--semester")
    watch.add_argument("--state-file", required=True)
    watch.add_argument("--kinds", default="quiz,homework,bulletin", help="Comma-separated kinds: quiz,homework,bulletin")
    watch.add_argument("--include-submitted", action="store_true")
    download = sub.add_parser("download")
    download.add_argument("--upload-json", required=True, help="Attachment object from an activity response.")
    download.add_argument("--destination", required=True)
    upload = sub.add_parser("upload")
    upload.add_argument("--file", required=True)
    upload.add_argument("--parent-type", required=True)
    upload.add_argument("--parent-id", type=int, required=True)
    upload.add_argument("--source", help="Only supply the value from the actual upload context.")
    upload.add_argument("--confirm", action="store_true")
    begin = sub.add_parser("begin-quiz", help="MUTATING: allocates a paper and creates an attempt.")
    begin.add_argument("--exam-id", type=int, required=True)
    begin.add_argument("--confirm-start", action="store_true")
    homework = sub.add_parser("prepare-homework", help="OFFLINE: create a review proposal.")
    homework.add_argument("--activity-id", type=int, required=True)
    homework.add_argument("--comment-file", required=True, help="UTF-8 text / HTML accepted by the course.")
    homework.add_argument("--upload-id", action="append", type=int)
    homework.add_argument("--draft", action="store_true")
    homework.add_argument("--submission-id", type=int)
    homework.add_argument("--mode", choices=["normal", "multiple"], default="normal")
    homework.add_argument("--multiple-choice-title")
    prepare = sub.add_parser("prepare-quiz", help="OFFLINE: encode answers for an existing attempt.")
    prepare.add_argument("--attempt", required=True)
    prepare.add_argument("--answers", required=True)
    prepare.add_argument("--explanation-file")
    submit = sub.add_parser("submit", help="MUTATING: submit the exact reviewed proposal once.")
    submit.add_argument("--proposal", required=True)
    submit.add_argument("--confirm", action="store_true")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "prepare-homework":
        result = homework_proposal(
            args.activity_id, comment=Path(args.comment_file).read_text(encoding="utf-8"),
            upload_ids=args.upload_id, draft=args.draft, submission_id=args.submission_id,
            mode=args.mode, multiple_choice_title=args.multiple_choice_title,
        )
        write_result(result, args.output)
        return 0
    if args.command == "prepare-quiz":
        result = quiz_proposal(read_json(args.attempt), read_json(args.answers), explanation=(
            Path(args.explanation_file).read_text(encoding="utf-8") if args.explanation_file else ""
        ))
        write_result(result, args.output)
        return 0
    # Fail before login or any network access when write approval is absent.
    if args.command in {"upload", "submit"}:
        require_confirmation(args.confirm)
    if args.command == "begin-quiz":
        require_confirmation(args.confirm_start)
    if args.command == "scan" and args.changes_output and not args.previous:
        raise ValueError("--changes-output requires --previous.")
    if args.command == "scan" and args.previous and args.output and Path(args.previous).resolve() == Path(args.output).resolve():
        raise ValueError("Previous and current snapshots must have different paths.")
    core = SKDLoginClient(credential_path=args.credential_path, max_retries=1)
    client = EcourseClient(core, session_state_path=args.session_state)
    try:
        client.authenticate()
        if args.command == "login":
            result = {"authenticated": True}
        elif args.command == "courses":
            result = client.courses(query=args.query, semester=args.semester)
        elif args.command == "course":
            result = {"modules": client.modules(args.course_id), "activities": client.activities(args.course_id),
                      "bulletins": client.bulletins(args.course_id)}
        elif args.command == "homework":
            result = client.homework(args.course_id)
        elif args.command == "quizzes":
            result = client.quizzes(args.course_id)
        elif args.command == "activity":
            result = client.activity(args.activity_id)
        elif args.command == "homework-records":
            result = client.homework_submissions(args.activity_id, group_id=args.group_id)
        elif args.command == "quiz":
            result = {"exam": client.quiz(args.exam_id), "records": client.quiz_submissions(args.exam_id)}
            if args.include_storage:
                result["storage"] = client.quiz_storage(args.exam_id)
        elif args.command == "scan":
            result = client.scan(course_ids=args.course_id, query=args.query, semester=args.semester,
                                 include_submitted=args.include_submitted)
            if args.previous:
                changes = snapshot_changes(read_json(args.previous), result)
                if args.changes_output:
                    write_result(changes, args.changes_output)
                else:
                    result["changes"] = changes
        elif args.command == "members":
            if args.course_id is not None:
                result = {"course_id": args.course_id, "role": args.role, "members": client.enrollments(args.course_id, role=args.role)}
            else:
                matches = client.courses(query=args.course_query, semester=args.semester)
                if not matches:
                    raise ValueError(f"No ecourse matched query: {args.course_query!r}")
                if len(matches) > 1:
                    result = {
                        "status": "ambiguous",
                        "courses": [{"id": c["id"], "name": c["name"], "course_code": c["course_code"], "semester": c["semester"]["name"]} for c in matches],
                    }
                else:
                    course = matches[0]
                    result = {
                        "status": "ok",
                        "course_id": course["id"],
                        "course_name": course["name"],
                        "course_code": course["course_code"],
                        "role": args.role,
                        "members": client.enrollments(course["id"], role=args.role),
                    }
        elif args.command == "watch":
            allowed_kinds = {k.strip() for k in args.kinds.split(",") if k.strip()}
            valid_kinds = {"quiz", "homework", "bulletin"}
            if not allowed_kinds or not allowed_kinds <= valid_kinds:
                raise ValueError(f"--kinds must be a comma-separated subset of {sorted(valid_kinds)}")
            state_path = Path(args.state_file)
            previous = read_json(state_path) if state_path.is_file() else None
            current = client.watch_snapshot(
                course_ids=args.course_id,
                query=args.query,
                semester=args.semester,
                include_submitted=args.include_submitted,
                include_bulletins="bulletin" in allowed_kinds,
            )
            result = summarize_watch_changes(previous, current, kinds=allowed_kinds)
            state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = state_path.with_suffix(state_path.suffix + ".tmp")
            tmp_path.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp_path.replace(state_path)
            result["state_file"] = str(state_path.resolve())
        elif args.command == "download":
            result = {"downloaded": str(client.download_upload(read_json(args.upload_json), args.destination).resolve())}
        elif args.command == "upload":
            result = client.upload_file(args.file, parent_type=args.parent_type, parent_id=args.parent_id, source=args.source, confirmed=args.confirm)
        elif args.command == "begin-quiz":
            result = client.begin_quiz(args.exam_id, confirmed=args.confirm_start)
        elif args.command == "submit":
            result = client.submit(read_json(args.proposal), confirmed=args.confirm)
        else:
            raise AssertionError(args.command)
        write_result(result, args.output)
        return 0
    finally:
        client.close()
        core.close()


if __name__ == "__main__":
    raise SystemExit(main())
