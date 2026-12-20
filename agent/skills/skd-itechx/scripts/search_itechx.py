"""Find published course pages and selected resources from iTechX's live data."""

from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import PurePosixPath
from unicodedata import normalize
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


REPO = "i-TechX/iTechX"
BRANCH = "file-base"
API = f"https://api.github.com/repos/{REPO}"
RAW = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"
BLOB = f"https://github.com/{REPO}/blob/{BRANCH}"
SITE = "https://i-techx.github.io/iTechX"
INDEX = f"{API}/contents/courses?ref={BRANCH}"
SEASONS = {"spring": 1, "summer": 2, "fall": 3, "winter": 4}

DOC_EXTENSIONS = {".pdf", ".ppt", ".pptx", ".md", ".mdx"}
EXCLUDED = re.compile(
    r"\b(?:answers?|exams?|homework|quiz(?:zes)?|recordings?|solutions?|videos?)\b"
    r"|作业|答案|考试|视频|试卷"
)
EXAM_EXCLUDED = re.compile(
    r"\b(?:answers?|homework|quiz(?:zes)?|recordings?|solutions?|videos?)\b"
    r"|作业|答案|视频"
)
EXAM_CATEGORY = (
    "试卷",
    re.compile(r"\b(?:exams?|midterms?|finals?|past\s+papers?)\b|考试|试卷|真题|期中|期末"),
)
CATEGORIES = (
    ("大纲", re.compile(r"\bsyllabus\b|课程大纲")),
    ("课件", re.compile(r"\b(?:slides?|lectures?(?!\s+notes?))\b|课件")),
    ("讲义", re.compile(r"\b(?:handouts?|notes?)\b|讲义")),
    ("复习", re.compile(r"\b(?:recitations?|reviews?|tutorials?)\b|复习|习题课")),
)


def read_json(url: str):
    request = Request(url, headers={"User-Agent": "skd-itechx-public-course-lookup"})
    try:
        with urlopen(request, timeout=15) as response:
            return json.load(response)
    except (OSError, ValueError) as exc:
        raise ValueError(f"{url}: {exc}") from exc


def course_meta(code: str) -> dict:
    meta = read_json(f"{RAW}/courses/{quote(code, safe='')}/meta.json")
    if (
        not isinstance(meta, dict)
        or meta.get("code") != code
        or not isinstance(meta.get("name"), str)
        or not isinstance(meta.get("semesters"), list)
    ):
        raise ValueError(f"{code}: invalid iTechX course metadata")
    return meta


def course_link(meta: dict) -> dict:
    code = meta["code"]
    return {
        "code": code,
        "name": meta["name"],
        "course_url": f"{SITE}/courses?{urlencode({'course_code': code})}",
    }


def resource_links(
    course: dict,
    sha: str,
    section: str,
    limit: int,
    *,
    include_exams: bool = False,
    all_semesters: bool = False,
) -> dict:
    semesters = [
        term for term in course["semesters"] if not section or term["course_id"].casefold() == section
    ]
    if not semesters:
        return {"term": None, "resources": []}

    tree = read_json(f"{API}/git/trees/{sha}?recursive=1")
    if (
        not isinstance(tree, dict)
        or tree.get("truncated") is not False
        or not isinstance(tree.get("tree"), list)
    ):
        raise ValueError(f"{course['code']}: invalid or truncated GitHub resource tree")

    excluded = EXAM_EXCLUDED if include_exams else EXCLUDED
    categories = (EXAM_CATEGORY, *CATEGORIES) if include_exams else CATEGORIES

    by_semester: dict[str, list[tuple[int, str, str]]] = {}
    for entry in tree["tree"]:
        if entry["type"] != "blob" or entry["mode"] == "120000":
            continue
        term_key, _, relative = entry["path"].partition("/")
        path = PurePosixPath(relative)
        if path.suffix.lower() not in DOC_EXTENSIONS:
            continue
        labels = re.sub(r"[_-]+", " ", str(path.with_suffix("")).casefold())
        if excluded.search(labels):
            continue
        for priority, (_, pattern) in enumerate(categories):
            if pattern.search(labels):
                by_semester.setdefault(term_key, []).append((priority, relative, entry["path"]))
                break

    semesters.sort(
        key=lambda term: (int(term["year"]), SEASONS.get(term["season"].casefold(), 0)),
        reverse=True,
    )
    if all_semesters:
        collected: list[dict] = []
        for term in semesters:
            key = f"{term['course_id']}_{term['season']}_{term['year']}"
            if key not in by_semester:
                continue
            ordered = sorted(
                by_semester[key],
                key=lambda item: (
                    item[0],
                    [
                        int(part) if i % 2 else part
                        for i, part in enumerate(re.split(r"(\d+)", item[1].casefold()))
                    ],
                ),
            )
            term_label = f"{term['season']} {term['year']}"
            for priority, relative, path in ordered:
                collected.append(
                    {
                        "title": unescape(PurePosixPath(relative).stem).replace("_", " "),
                        "category": categories[priority][0],
                        "term": term_label,
                        "url": f"{BLOB}/courses/{quote(course['code'], safe='')}/{quote(path)}",
                    }
                )
        if include_exams:
            # Keep past exams first across semesters while preserving newest-first order inside each category
            exam_first = [item for item in collected if item["category"] == "试卷"]
            others = [item for item in collected if item["category"] != "试卷"]
            collected = [*exam_first, *others]
        return {"term": "all", "resources": collected[:limit]}

    for term in semesters:
        key = f"{term['course_id']}_{term['season']}_{term['year']}"
        if key not in by_semester:
            continue
        ordered = sorted(
            by_semester[key],
            key=lambda item: (
                item[0],
                [
                    int(part) if i % 2 else part
                    for i, part in enumerate(re.split(r"(\d+)", item[1].casefold()))
                ],
            ),
        )
        return {
            "term": {key: term[key] for key in ("course_id", "season", "year")},
            "resources": [
                {
                    "title": unescape(PurePosixPath(relative).stem).replace("_", " "),
                    "category": categories[priority][0],
                    "url": f"{BLOB}/courses/{quote(course['code'], safe='')}/{quote(path)}",
                }
                for priority, relative, path in ordered[:limit]
            ],
        }
    return {"term": None, "resources": []}


def lookup(
    query: str,
    limit: int,
    *,
    include_exams: bool = False,
    all_semesters: bool = False,
) -> dict:
    index = read_json(INDEX)
    if not isinstance(index, list):
        raise ValueError("Invalid iTechX course index from GitHub")
    courses = {entry["name"]: entry["sha"] for entry in index if entry["type"] == "dir"}
    label = " ".join(normalize("NFKC", query).casefold().split())
    compact = label.replace(" ", "")
    codes = {code.casefold(): code for code in courses}
    section = ""
    if compact in codes:
        meta = course_meta(codes[compact])
    elif re.fullmatch(r"[a-z]+\d+[a-z]*(?:\.\d+)?", label):
        base, dot, _ = compact.partition(".")
        if not dot or base not in codes:
            return {"status": "not_found", "query": query}
        meta = course_meta(codes[base])
        section = compact
        if not any(term["course_id"].casefold() == section for term in meta["semesters"]):
            return {"status": "not_found", "query": query}
    else:
        with ThreadPoolExecutor(max_workers=6) as pool:
            titles = [
                (meta, " ".join(normalize("NFKC", meta["name"]).casefold().split()))
                for meta in pool.map(course_meta, courses)
            ]
        matches = [meta for meta, title in titles if title == label] or [
            meta for meta, title in titles if label in title
        ]
        if not matches:
            return {"status": "not_found", "query": query}
        if len(matches) > 1:
            return {"status": "ambiguous", "courses": [course_link(meta) for meta in matches]}
        meta = matches[0]

    return {
        "status": "ok",
        **course_link(meta),
        **resource_links(
            meta,
            courses[meta["code"]],
            section,
            limit,
            include_exams=include_exams,
            all_semesters=all_semesters,
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="iTechX course code or published title")
    parser.add_argument("--limit", type=int, default=5, help="maximum resource links (1–10, default 5)")
    parser.add_argument("--include-exams", action="store_true", help="include past exam papers (still excludes answer keys)")
    parser.add_argument("--all-semesters", action="store_true", help="search across all published semesters")
    args = parser.parse_args(argv)
    if not args.query.strip() or not 1 <= args.limit <= 10:
        parser.error("provide a non-empty course query and a resource limit from 1 to 10")
    try:
        result = lookup(
            args.query,
            args.limit,
            include_exams=args.include_exams,
            all_semesters=args.all_semesters,
        )
    except (ValueError, KeyError, TypeError) as exc:
        print(f"iTechX lookup failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
