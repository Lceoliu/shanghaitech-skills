import importlib.util
import json
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "agent/skills/skd-course-hub/scripts/export_course_hub.py"
SPEC = importlib.util.spec_from_file_location("course_hub_public", SCRIPT)
HUB = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HUB)


def test_saved_hub_matches_public_sources_exactly_without_ids(tmp_path, monkeypatch, capsys):
    payloads = {
        "hub.json": {"identity": {"course_code": "CS100.01", "course_name": "Test course"}},
        "bench.json": {"courses": [
            {"code": "CS100A", "url": "https://coursebench.org/course/199"},
            {"code": "CS100", "url": "https://coursebench.org/course/100", "review_count": 4},
        ]},
        "public.json": {"status": "ok", "code": "CS100", "course_url": "https://i-techx.github.io/iTechX/courses?course_code=CS100", "resources": []},
    }
    for name, data in payloads.items():
        (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")

    def unexpected_login(*args, **kwargs):
        raise AssertionError("saved mode must not initialize an IDS client")

    monkeypatch.setattr(HUB, "SKDLoginClient", unexpected_login)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--saved-hub", str(tmp_path / "hub.json"),
                                      "--coursebench-json", str(tmp_path / "bench.json"),
                                      "--itechx-json", str(tmp_path / "public.json")])
    assert HUB.main() == 0
    output = json.loads(capsys.readouterr().out)["public_course_sources"]
    assert [row["code"] for row in output["coursebench"]["courses"]] == ["CS100"]
    assert output["itechx"]["status"] == "matched"
