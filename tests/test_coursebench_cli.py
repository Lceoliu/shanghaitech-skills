"""Offline CourseBench tests using sanitized fixtures shaped like the public GET responses."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest


SCRIPT = Path(__file__).parents[1] / "agent/skills/skd-coursebench/scripts/coursebench.py"
SPEC = importlib.util.spec_from_file_location("coursebench_cli", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)

CATALOG = "/v1/course/all"
DETAIL = "/v1/course/347"
COMMENTS = "/v1/comment/course/347"

COURSE = {
    "id": 347,
    "code": "CS101",
    "name": "算法与数据结构",
    "institute": "信息科学与技术学院",
    "credit": 4,
    "score": [3.25, 2.75, 2.5, 4.25],
    "comment_num": 4,
}
GROUP = {"id": 52, "code": "20252", "teachers": [{"id": 9, "name": "示例教师"}]}
REVIEW = {
    "id": 44,
    "title": "作业",
    "content": "作业量中等。" * 150,
    "semester": 202502,
    "group": GROUP,
    "is_fold": False,
    "is_covered": False,
    "user": {"id": 100, "nickname": "UNSAFE_IDENTITY"},
    "is_anonymous": False,
    "cover_content": "MODERATOR_NOTE",
}


def stub_http(monkeypatch, responses):
    requests = []

    def open_response(request, *, timeout):
        assert request.get_method() == "GET"
        assert request.full_url.startswith("https://coursebench.org/v1/")
        assert not request.has_header("Cookie")
        assert request.get_header("User-agent").startswith("skd-coursebench/")
        path = request.full_url.removeprefix("https://coursebench.org")
        requests.append(path)
        response = responses[path]
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(json.dumps(response).encode("utf-8"))

    monkeypatch.setattr(cli, "urlopen", open_response)
    return requests


@pytest.mark.parametrize(
    "query,matched",
    [("  cS101 ", 2), ("算法与数据结构", 1), ("abcdef不匹配", 0)],
)
def test_search_matches_course_names_or_codes_and_bounds_output(monkeypatch, capsys, query, matched):
    requests = stub_http(
        monkeypatch,
        {CATALOG: {"error": False, "data": [{**COURSE, "id": 5, "code": "CS101A", "name": "其他"}, COURSE]}},
    )

    assert cli.main(["search", query, "--limit", "1"]) == 0
    result = json.loads(capsys.readouterr().out)

    assert requests == [CATALOG]
    assert result["matched"] == matched
    assert [course["id"] for course in result["courses"]] == ([347] if matched else [])
    if matched:
        assert result["courses"][0]["url"] == "https://coursebench.org/course/347"


def test_detail_does_not_request_reviews_by_default(monkeypatch, capsys):
    course = {**COURSE, "comment_num": 2, "groups": [GROUP]}
    requests = stub_http(monkeypatch, {DETAIL: {"error": False, "data": course}})

    assert cli.main(["show", "347"]) == 0
    result = json.loads(capsys.readouterr().out)

    assert requests == [DETAIL]
    assert result["course"]["teachers"] == ["示例教师"]
    assert result["course"]["ratings"] is None
    assert "reviews" not in result


def test_reviews_are_bounded_and_omit_reviewer_fields_and_moderated_text(monkeypatch, capsys):
    reviews = [
        {**REVIEW, "is_fold": True, "content": "FOLDED_TEXT"},
        {**REVIEW, "is_covered": True, "content": "COVERED_TEXT"},
        REVIEW,
        {**REVIEW, "title": "NOT_SAMPLED"},
    ]
    requests = stub_http(
        monkeypatch,
        {
            DETAIL: {"error": False, "data": {**COURSE, "groups": [GROUP]}},
            COMMENTS: {"error": False, "data": reviews},
        },
    )

    assert cli.main(["show", "347", "--reviews", "1"]) == 0
    output = capsys.readouterr().out
    result = json.loads(output)

    assert requests == [DETAIL, COMMENTS]
    assert result["course"]["ratings"] == {
        "quality": 3.25, "workload": 2.75, "difficulty": 2.5, "grading": 4.25
    }
    assert result["visible_review_count"] == 2
    assert result["reviews"] == [{
        "title": "作业",
        "semester": "2025年春学期",
        "teachers": ["示例教师"],
        "excerpt": REVIEW["content"][:800],
        "truncated": True,
    }]
    assert all(
        word not in output
        for word in ("UNSAFE_IDENTITY", "MODERATOR_NOTE", "FOLDED_TEXT", "COVERED_TEXT", "NOT_SAMPLED")
    )


def test_zero_public_reviews_is_successful(monkeypatch, capsys):
    stub_http(
        monkeypatch,
        {
            DETAIL: {"error": False, "data": {**COURSE, "groups": []}},
            COMMENTS: {"error": False, "data": []},
        },
    )

    assert cli.main(["show", "347", "--reviews", "1"]) == 0
    result = json.loads(capsys.readouterr().out)

    assert result["visible_review_count"] == 0
    assert result["reviews"] == []


@pytest.mark.parametrize(
    "status,api_code,exit_code,message",
    [(400, "25", 3, "was not found"), (400, "32", 1, "HTTP 400"), (503, "32", 1, "HTTP 503")],
)
def test_only_documented_detail_error_is_a_not_found(monkeypatch, capsys, status, api_code, exit_code, message):
    body = io.BytesIO(json.dumps({"error": True, "code": api_code}).encode("utf-8"))
    error = HTTPError(f"https://coursebench.org{DETAIL}", status, "test", None, body)
    stub_http(monkeypatch, {DETAIL: error})

    assert cli.main(["show", "347"]) == exit_code
    captured = capsys.readouterr()

    assert captured.out == ""
    assert message in captured.err


@pytest.mark.parametrize(
    "response",
    [
        URLError("offline"),
        {"error": True, "code": "32"},
        {"error": False, "data": {"unexpected": []}},
        {"error": False, "data": [{"id": 5, "name": "missing code"}]},
    ],
)
def test_connection_or_response_errors_are_not_empty_search_results(monkeypatch, capsys, response):
    stub_http(monkeypatch, {CATALOG: response})

    assert cli.main(["search", "CS101"]) == 1
    captured = capsys.readouterr()

    assert captured.out == ""
    assert "CourseBench:" in captured.err


@pytest.mark.parametrize(
    "argv", [["search", "   "], ["search", "CS101", "--limit", "21"], ["show", "0"], ["show", "347", "--reviews", "11"]]
)
def test_invalid_parameters_are_rejected_before_network(monkeypatch, argv):
    requests = stub_http(monkeypatch, {})

    with pytest.raises(SystemExit) as error:
        cli.main(argv)

    assert error.value.code == 2
    assert requests == []
