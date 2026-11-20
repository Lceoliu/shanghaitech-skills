import importlib.util
import json
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "agent/skills/skd-assignment-submit/scripts/submission.py"
SPEC = importlib.util.spec_from_file_location("submission", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
BB = "https://elearning.shanghaitech.edu.cn:8443/webapps/assignment/uploadAssignment?content_id=_2_1&course_id=_1_1"
GS = "https://www.gradescope.com/courses/10/assignments/20"


def prepare(tmp_path, capsys, platform, url, suffix, *extra):
    file = tmp_path / f"example.{suffix}"
    file.write_bytes(b"fictional test data")
    plan = tmp_path / "private.json"
    kind = "files" if platform == "blackboard" else ("pdf" if suffix == "pdf" else "code")
    assert MODULE.main(["prepare", platform, "--url", url, "--course", "TEST",
                        "--assignment", "A1", "--kind", kind, "--file", str(file), "--out", str(plan), *extra]) == 0
    capsys.readouterr()
    return file, plan


def test_blackboard_rejects_wrong_target_and_duplicate_and_compares_receipt(tmp_path, capsys):
    file, plan = prepare(tmp_path, capsys, "blackboard", BB, "txt")
    args = ["start", str(plan), "--current-url", BB, "--previous", "BEFORE-001"]
    with pytest.raises(SystemExit) as refusal:
        MODULE.main(args)
    assert refusal.value.code == 2 and not MODULE.attempt_path(plan).exists()
    assert MODULE.main(["start", str(plan), "--current-url", BB.replace("_2_1", "_3_1"),
                        "--previous", "none", "--confirm"]) == 2
    assert not MODULE.attempt_path(plan).exists()
    assert MODULE.main([*args, "--confirm"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ready_for_browser"
    assert MODULE.main([*args, "--confirm"]) == 2
    base = ["receipt", str(plan), "--current-url", BB, "--page-url", BB, "--submitted", "--reference"]
    assert MODULE.main([*base, "BEFORE-001"]) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "unconfirmed"
    assert MODULE.main([*base, "AFTER-002"]) == 0
    assert json.loads(capsys.readouterr().out)["reference"] == "AFTER-002"


def test_changed_file_cannot_start_and_gradescope_upload_is_not_a_receipt(tmp_path, capsys):
    file, plan = prepare(tmp_path, capsys, "gradescope", GS, "pdf")
    args = ["start", str(plan), "--current-url", GS, "--previous", "100", "--confirm"]
    original = file.read_bytes()
    file.write_bytes(b"new")
    assert MODULE.main(args) == 2
    file.write_bytes(original)
    assert MODULE.main(args) == 0
    capsys.readouterr()
    verify = ["receipt", str(plan), "--current-url", GS, "--page-url"]
    assert MODULE.main([*verify, GS+"/submissions/101"]) == 3  # file visible alone is insufficient
    capsys.readouterr()
    assert MODULE.main([*verify, GS.replace("/20","/21")+"/submissions/101", "--submitted"]) == 2
    assert MODULE.main([*verify, GS+"/submissions/101", "--submitted"]) == 0
    assert json.loads(capsys.readouterr().out)["reference"] == "101"


def test_hydro_preserves_domain_and_task(tmp_path, capsys):
    site = "https://oj.example.test/d/class"
    tid = "1" * 24
    file, plan = prepare(tmp_path, capsys, "hydro", site+"/p/P100?tid="+tid, "py", "--site", site, "--language", "py")
    assert MODULE.read(plan)["url"] == site + "/p/P100/submit?tid=" + tid
    with pytest.raises(ValueError):
        MODULE.canonical("hydro", "https://oj.example.test/d/other/p/P100", site)
    with pytest.raises(ValueError):
        MODULE.canonical("hydro", site + "/p/P100?tid=" + tid + "&tid=" + tid, site)
