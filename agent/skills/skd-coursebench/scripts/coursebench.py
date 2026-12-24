"""Bounded, anonymous reads of ShanghaiTech CourseBench's public API."""

from __future__ import annotations

import argparse
import json
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE_URL = "https://coursebench.org"
CATALOG_PATH = "/v1/course/all"
USER_AGENT = "skd-coursebench/0.1 (+https://github.com/Lceoliu/shanghaitech-skills)"
SCORE_FIELDS = ("quality", "workload", "difficulty", "grading")
TERMS = {1: "秋学期", 2: "春学期", 3: "暑学期"}
EXCERPT_LENGTH = 800


class CourseBenchError(Exception):
    """A network, API, or response-contract error."""


class CourseNotFound(CourseBenchError):
    """The course detail API returned the documented not-found error."""


def get_data(path: str, data_type: type, *, course_id: int | None = None):
    request = Request(
        f"{BASE_URL}{path}",
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    status = 200
    try:
        try:
            response = urlopen(request, timeout=15)
        except HTTPError as error:
            response = error
            status = error.code
        with response:
            if status != 200 and (status != 400 or course_id is None):
                raise CourseBenchError(f"{path}: HTTP {status}")
            payload = json.load(response)
    except (OSError, ValueError) as error:
        raise CourseBenchError(f"{path}: {error}") from error

    if not isinstance(payload, dict):
        raise CourseBenchError(f"{path}: invalid response envelope")
    if status == 400 and payload.get("error") is True and payload.get("code") == "25":
        raise CourseNotFound(f"course ID {course_id} was not found")
    if status != 200 or payload.get("error") is not False:
        raise CourseBenchError(f"{path}: API error (HTTP {status})")
    if not isinstance(payload.get("data"), data_type):
        raise CourseBenchError(f"{path}: unexpected data type")
    return payload["data"]


def require_fields(row, label: str, **fields) -> None:
    if not isinstance(row, dict):
        raise CourseBenchError(f"{label}: expected an object")
    for key, expected in fields.items():
        if key not in row or not isinstance(row[key], expected):
            raise CourseBenchError(f"{label}: invalid field {key}")


def course_info(row: dict) -> dict:
    require_fields(
        row, "course", id=int, code=str, name=str, institute=str, comment_num=int
    )
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "institute": row["institute"],
        "review_count": row["comment_num"],
        "url": f'{BASE_URL}/course/{row["id"]}',
    }


def search(query: str, limit: int) -> dict:
    needle = query.casefold()
    matches = []
    # The public catalog route does not accept a server-side search or limit.
    for row in get_data(CATALOG_PATH, list):
        course = course_info(row)
        code, name = course["code"].casefold(), course["name"].casefold()
        if needle in code or needle in name:
            rank = 0 if needle == code else (1 if needle == name else 2)
            matches.append((rank, code, name, course["id"], course))
    matches.sort(key=lambda item: item[:4])
    return {
        "query": query,
        "matched": len(matches),
        "courses": [item[-1] for item in matches[:limit]],
    }


def teacher_names(group: dict) -> list[str]:
    require_fields(group, "course group", teachers=list)
    for teacher in group["teachers"]:
        require_fields(teacher, "teacher", name=str)
    return [teacher["name"] for teacher in group["teachers"] if teacher["name"]]


def review_excerpt(row: dict) -> dict:
    require_fields(row, "review", title=str, content=str, semester=int, group=(dict, type(None)))
    year, term = divmod(row["semester"], 100)
    content = row["content"].strip()
    return {
        "title": row["title"],
        "semester": f"{year}年{TERMS[term]}" if term in TERMS else None,
        "teachers": teacher_names(row["group"]) if row["group"] is not None else [],
        "excerpt": content[:EXCERPT_LENGTH],
        "truncated": len(content) > EXCERPT_LENGTH,
    }


def show(course_id: int, review_limit: int) -> dict:
    row = get_data(f"/v1/course/{course_id}", dict, course_id=course_id)
    course = course_info(row)
    if course["id"] != course_id:
        raise CourseBenchError("course detail: ID does not match the requested course")
    require_fields(row, "course detail", credit=(int, float), groups=list, score=list)
    scores = row["score"]
    if len(scores) != len(SCORE_FIELDS) or not all(isinstance(n, (int, float)) for n in scores):
        raise CourseBenchError("course detail: invalid score dimensions")
    course["credit"] = row["credit"]
    # Match the official site's minimum of three reviews before showing ratings.
    course["ratings"] = (
        dict(zip(SCORE_FIELDS, (round(n, 2) for n in scores)))
        if course["review_count"] >= 3 and any(scores)
        else None
    )
    course["teachers"] = sorted({name for group in row["groups"] for name in teacher_names(group)})
    result = {"course": course}
    if review_limit:
        visible = []
        for review in get_data(f"/v1/comment/course/{course_id}", list):
            require_fields(review, "review", is_fold=bool, is_covered=bool)
            if not review["is_fold"] and not review["is_covered"]:
                visible.append(review)
        result["visible_review_count"] = len(visible)
        result["reviews"] = [review_excerpt(review) for review in visible[:review_limit]]
    return result


def nonblank(value: str) -> str:
    if not value.strip():
        raise argparse.ArgumentTypeError("query must not be blank")
    return value.strip()


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("course ID must be positive")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read public ShanghaiTech CourseBench data.")
    commands = parser.add_subparsers(dest="command", required=True)
    search_parser = commands.add_parser("search", help="Match a course code or name.")
    search_parser.add_argument("query", type=nonblank)
    search_parser.add_argument("--limit", type=int, choices=range(1, 21), default=10)
    show_parser = commands.add_parser("show", help="Show one course and optional review excerpts.")
    show_parser.add_argument("course_id", type=positive_int)
    show_parser.add_argument("--reviews", type=int, choices=range(1, 11), default=0)
    args = parser.parse_args(argv)

    try:
        if args.command == "search":
            result = search(args.query, args.limit)
        else:
            result = show(args.course_id, args.reviews)
    except CourseNotFound as error:
        print(f"CourseBench: {error}", file=sys.stderr)
        return 3
    except CourseBenchError as error:
        print(f"CourseBench: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
