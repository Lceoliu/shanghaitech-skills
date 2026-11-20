"""Offline tests of the public iTechX lookup against representative upstream shapes."""

import importlib.util
import json
from pathlib import Path
from urllib.error import HTTPError

import pytest


@pytest.fixture
def cli():
    script = (
        Path(__file__).parents[1] / "agent" / "skills" / "skd-itechx"
        / "scripts" / "search_itechx.py"
    )
    spec = importlib.util.spec_from_file_location("search_itechx", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def upstream(cli, monkeypatch):
    titles = {
        "CS100": ("Introduction to Programming", "Fall", "2024"),
        "SI100B": ("Introduction to Information Science and Technology", "Fall", "2022"),
    }
    api = {
        cli.INDEX: [
            {"name": code, "path": f"courses/{code}", "type": "dir", "sha": f"{code}-tree"}
            for code in titles
        ]
    }
    for code, (name, season, year) in titles.items():
        api[f"{cli.RAW}/courses/{code}/meta.json"] = {
            "code": code,
            "name": name,
            "semesters": [{"season": season, "year": year, "course_id": f"{code}.01"}],
        }
    offering = "CS100.01_Fall_2024"
    api[f"{cli.API}/git/trees/CS100-tree?recursive=1"] = {
        "truncated": False,
        "tree": [
            {"path": path, "type": "blob", "mode": "100644"}
            for path in (
                "meta.json",
                f"{offering}/Lecture Slides 教学课件/Lecture_10_C_Summary.pdf",
                f"{offering}/Lecture Slides 教学课件/Lecture_0_Introduction.pdf",
                f"{offering}/Lecture Slides 教学课件/Lecture_1_The_First_C_Program.pdf",
                f"{offering}/Exam 考试/answers.pdf",
                f"{offering}/Homework 作业/CS100_2024Fall_hw1.zip",
            )
        ],
    }
    api[f"{cli.API}/git/trees/SI100B-tree?recursive=1"] = {"truncated": False, "tree": []}
    monkeypatch.setattr(cli, "read_json", api.__getitem__)
    return api


def test_code_matches_published_course_and_selects_teaching_docs(cli, upstream):
    result = cli.lookup("ｃｓ１００.01", limit=5)

    assert result["status"] == "ok"
    assert result["course_url"] == "https://i-techx.github.io/iTechX/courses?course_code=CS100"
    assert result["term"] == {"course_id": "CS100.01", "season": "Fall", "year": "2024"}
    assert [item["title"] for item in result["resources"]] == [
        "Lecture 0 Introduction", "Lecture 1 The First C Program", "Lecture 10 C Summary"
    ]
    assert result["resources"][0]["url"] == (
        "https://github.com/i-TechX/iTechX/blob/file-base/courses/CS100/CS100.01_Fall_2024/"
        "Lecture%20Slides%20%E6%95%99%E5%AD%A6%E8%AF%BE%E4%BB%B6/Lecture_0_Introduction.pdf"
    )


def test_names_match_published_titles_and_disambiguate(cli, upstream):
    assert cli.lookup(" introduction TO programming ", limit=1)["code"] == "CS100"
    result = cli.lookup("Introduction", limit=1)

    assert result["status"] == "ambiguous"
    assert [course["code"] for course in result["courses"]] == ["CS100", "SI100B"]


def test_no_course_and_no_selected_resources_are_distinct(cli, upstream, capsys):
    assert cli.main(["XX9999"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "not_found"
    course = cli.lookup("SI100B", limit=5)
    assert course["status"] == "ok"
    assert course["term"] is None
    assert course["resources"] == []


def test_upstream_http_failure_is_not_no_match(cli, monkeypatch, capsys):
    def rate_limited(request, **kwargs):
        assert request.full_url == cli.INDEX
        raise HTTPError(request.full_url, 403, "API rate limit exceeded", {}, None)

    monkeypatch.setattr(cli, "urlopen", rate_limited)

    assert cli.main(["CS100"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "403" in output.err and "rate limit exceeded" in output.err


def test_truncated_tree_is_not_no_resources(cli, upstream, capsys):
    upstream[f"{cli.API}/git/trees/CS100-tree?recursive=1"]["truncated"] = True

    assert cli.main(["CS100"]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert "truncated GitHub resource tree" in output.err
