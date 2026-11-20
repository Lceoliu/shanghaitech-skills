import importlib.util
import json
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "agent/skills/skd-deadlines/scripts/deadlines.py"
SPEC = importlib.util.spec_from_file_location("merge_deadlines", SKILL)
MERGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MERGE)


def test_merge_reuses_nextddl_shape_but_not_derived_submission_status(tmp_path, capsys):
    inputs = {
        "nextddl": {"items": [{"id": 1, "platform": "Hydro", "title": "Expired not verified", "due": 1803000000, "submitted": True}]},
        "ecourse": {"items": [
            {"title": "Known submission", "course_name": "Test A", "due": 1803000000, "submitted": True},
            {"title": "Date unknown", "course_name": "Test A", "due": None, "submitted": None},
        ]},
        "blackboard": [{"id": "bb", "title": "Blackboard assignment", "course": "Test A", "due": 1803100000, "submitted": False}],
        "gradescope": [{"title": "GS assignment", "status": "No Submission", "due_dates": [1803200000]}],
        "hydro": {"collection": "homework", "items": [{
            "id": "hydro", "url": "https://example.invalid/d/test/homework/123",
            "title": "Normal and final", "due_at": "2027-02-20T08:00:00+08:00",
            "hard_deadline_at": "2027-02-21T00:00:00Z", "submitted": False,
        }]},
    }
    argv = []
    for source, value in inputs.items():
        file = tmp_path / f"{source}.json"
        file.write_text(json.dumps(value), encoding="utf-8")
        argv.extend(["--source", f"{source}={file}"])
    calendar = tmp_path / "week.ics"
    assert MERGE.main(argv + ["--ics", str(calendar)]) == 0
    payload = json.loads(capsys.readouterr().out)
    lookup = {r["title"]: r for r in payload["items"]}
    assert "Known submission" not in lookup
    assert lookup["Expired not verified"]["submitted"] is None
    assert lookup["Date unknown"]["due"] is None
    assert lookup["Blackboard assignment"]["submitted"] is None
    assert lookup["GS assignment"]["submitted"] is False
    assert lookup["Normal and final"]["submitted"] is None
    assert lookup["Normal and final"]["hard_due"] - lookup["Normal and final"]["due"] == 86400
    data = calendar.read_bytes()
    assert b"\r\r\n" not in data
    assert data.count(b"BEGIN:VEVENT") == 4
    assert b"Date unknown" not in data


def test_partial_input_never_writes_a_calendar(tmp_path, capsys):
    good = tmp_path / "data.json"
    good.write_text('{"items":[{"title":"Found","due":1803000000}]}', encoding="utf-8")
    calendar = tmp_path / "partial.ics"
    assert MERGE.main(["--source", f"ecourse={good}", "--source", f"hydro={tmp_path / 'missing.json'}",
                       "--ics", str(calendar)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "partial"
    assert result["items"][0]["title"] == "Found"
    assert not calendar.exists()


def test_live_refresh_distinguishes_skipped_source_and_exports_calendar(tmp_path, capsys, monkeypatch):
    def live(args, skills_home):
        assert args.refresh == [] and skills_home.name == "skills"
        yield "ecourse", "ok", {"items": [{"title": "Fresh assignment", "due": 1803000000}]}, None
        yield "hydro", "skipped", None, "account_or_session_not_configured"

    monkeypatch.setattr(MERGE, "payloads", live)
    calendar = tmp_path / "live.ics"
    assert MERGE.main(["--refresh", "--ics", str(calendar)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "ok" and result["sources"][1]["status"] == "skipped"
    assert result["items"][0]["title"] == "Fresh assignment"
    assert calendar.read_bytes().count(b"BEGIN:VEVENT") == 1


def test_named_live_refresh_does_not_export_incomplete_calendar(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(MERGE, "payloads", lambda args, path: [
        ("ecourse", "ok", {"items": [{"title": "Fresh assignment", "due": 1803000000}]}, None),
        ("hydro", "error", None, "account_or_session_not_configured"),
    ])
    calendar = tmp_path / "partial.ics"
    assert MERGE.main(["--refresh", "ecourse", "hydro", "--ics", str(calendar)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "partial" and len(result["items"]) == 1
    assert not calendar.exists()
