import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CLI = Path(__file__).resolve().parents[1] / "agent" / "skills" / "skd-opensist" / "scripts" / "opensist.py"


@pytest.fixture
def snapshot(tmp_path):
    data = {
        "source": "https://opensist.tech/",
        "snapshot_date": "2026-10-07",
        "timezone": "Asia/Shanghai",
        "programs": [
            {"ProgramID": 7, "University": "Mock University", "Program": "Computer Science",
             "Degree": "MS", "Region": ["Test Region", "Other Region"], "Description": "PRIVATE-NARRATIVE"},
            {"ProgramID": 8, "University": "Mock University", "Program": "Design"},
            {"ProgramID": 9, "University": "Other University", "Program": "Computer Science"},
        ],
        "applicants": [{"ApplicantID": 1, "Name": "PRIVATE-NAME", "GPA": "PRIVATE-GPA"}],
        "applications": [
            {"ProgramID": 7, "ApplicantID": i, "Result": "PRIVATE-RESULT", "Season": "PRIVATE-SEASON"}
            for i in range(1, 6)
        ] + [{"ProgramID": "7", "ApplicantID": "1"}] + [
            {"ProgramID": 8, "ApplicantID": 2} for _ in range(8)
        ],
    }
    path = tmp_path / "opensist_dataset.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8-sig")
    os.utime(path, (1_700_000_000, 1_700_000_000))
    return path


def cli(snapshot, *arguments):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(CLI), "--snapshot", str(snapshot), *arguments],
        text=True,
        capture_output=True,
        encoding="utf-8",
    )


def test_search_uses_metadata_and_allowlists_fields(snapshot):
    result = cli(snapshot, "search", "ＭＯＣＫ computer REGION ms", "--limit", "1")
    assert result.returncode == 0, result.stderr
    assert "PRIVATE-" not in result.stdout + result.stderr
    assert json.loads(result.stdout) == {
        "source": "https://opensist.tech/",
        "snapshot_date": "2026-10-07",
        "timezone": "Asia/Shanghai",
        "match_count": 1,
        "matches": [{
            "program_id": "7", "university": "Mock University", "program": "Computer Science",
            "degree": "MS", "regions": ["Test Region", "Other Region"],
        }],
    }
    no_match = cli(snapshot, "search", "absent")
    assert no_match.returncode == 0, no_match.stderr
    assert json.loads(no_match.stdout)["matches"] == []


def test_show_project_and_unknown_id(snapshot):
    known = cli(snapshot, "show", "8")
    assert known.returncode == 0, known.stderr
    assert json.loads(known.stdout)["project"] == {
        "program_id": "8", "university": "Mock University", "program": "Design",
        "degree": None, "regions": [],
    }
    unknown = cli(snapshot, "show", "9999")
    assert unknown.returncode == 3
    assert unknown.stdout == ""
    assert "not found in this snapshot" in unknown.stderr


def test_preserves_real_export_style_project_ids(snapshot):
    project_id = "@Université Example / AI & Computing (MS)"
    data = json.loads(snapshot.read_text(encoding="utf-8-sig"))
    data["programs"][0]["ProgramID"] = project_id
    for row in data["applications"]:
        if str(row["ProgramID"]) == "7":
            row["ProgramID"] = project_id
    snapshot.write_text(json.dumps(data), encoding="utf-8")

    searched = cli(snapshot, "search", project_id)
    assert searched.returncode == 0, searched.stderr
    assert json.loads(searched.stdout)["matches"][0]["program_id"] == project_id
    known = cli(snapshot, "show", project_id)
    assert known.returncode == 0, known.stderr
    assert json.loads(known.stdout)["project"]["program_id"] == project_id
    summary = cli(snapshot, "summary", project_id)
    assert summary.returncode == 0, summary.stderr
    assert json.loads(summary.stdout)["summary"]["application_record_count"] == 6


@pytest.mark.parametrize(
    ("project", "expected"),
    [
        ("7", {"status": "reported", "application_record_count": 6, "minimum_distinct_contributors": 5}),
        ("8", {"status": "suppressed", "minimum_distinct_contributors": 5}),
        ("9", {"status": "suppressed", "minimum_distinct_contributors": 5}),
    ],
)
def test_summary_reports_only_counts_with_enough_distinct_contributors(snapshot, project, expected):
    result = cli(snapshot, "summary", project)
    assert result.returncode == 0, result.stderr
    assert "PRIVATE-" not in result.stdout + result.stderr
    assert json.loads(result.stdout)["summary"] == expected


@pytest.mark.parametrize("applications", [None, [{"ProgramID": 7}]])
def test_summary_without_verifiable_application_links(snapshot, applications):
    data = json.loads(snapshot.read_text(encoding="utf-8-sig"))
    if applications is None:
        del data["applications"]
    else:
        data["applications"] = applications
    snapshot.write_text(json.dumps(data), encoding="utf-8")
    result = cli(snapshot, "summary", "7")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["summary"] == {"status": "unavailable"}


@pytest.mark.parametrize(
    ("key", "value", "error"),
    [
        ("snapshot_date", "2026-02-30", "not a valid calendar date"),
        ("programs", {"PRIVATE-NAME": "PRIVATE-GPA"}, "must include a programs list"),
    ],
)
def test_invalid_snapshot_does_not_echo_data(snapshot, key, value, error):
    data = json.loads(snapshot.read_text(encoding="utf-8-sig"))
    data[key] = value
    snapshot.write_text(json.dumps(data), encoding="utf-8")
    result = cli(snapshot, "search", "Mock")
    assert result.returncode == 1
    assert result.stdout == ""
    assert error in result.stderr
    assert "PRIVATE-" not in result.stderr
