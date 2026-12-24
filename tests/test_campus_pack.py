"""Offline checks for routing and installation of the ShanghaiTech Agent Pack."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "agent"
ROUTE = AGENT / "skills/skd-campus/scripts/route.py"
INSTALL = AGENT / "scripts/install_skills.py"


def run(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(script), *args],
        cwd=ROOT, encoding="utf-8", capture_output=True,
    )


def test_catalog_covers_all_platforms():
    result = run(ROUTE, "--list")
    assert result.returncode == 0, result.stderr
    catalog = json.loads(result.stdout)
    assert len(catalog) == 16
    assert {item["id"] for item in catalog} == {
        "blackboard", "piazza", "ecourse", "campus-mail", "egate", "eams",
        "coursebench", "gradescope", "oj", "opensist", "oa", "itechx", "epan", "replay", "genai", "si100b-studio",
    }
    for item in catalog:
        if item["status"] == "packaged":
            assert (AGENT / "skills" / item["skill"] / "SKILL.md").is_file()
        else:
            assert item["status"] == "planned" and "skill" not in item


def test_known_platform_aliases_dont_execute_tools():
    for alias, name, status in (
        ("上科大 Blackboard", "blackboard", "packaged"),
        ("上科大 GenAI", "genai", "packaged"),
        ("校园消息中心", "center", "packaged"),
        ("课程知识库", "center", "packaged"),
        ("教师信息数据库", "center", "packaged"),
        ("假期离返校登记", "egate", "packaged"),
        ("https://genai.shanghaitech.edu.cn/dialogue", "genai", "packaged"),
        ("上科大 AI 对话", "genai", "packaged"),
        ("上海科技大学的 E 云课堂", "ecourse", "packaged"),
        ("https://coursebench.geekpie.club/", "coursebench", "packaged"),
        ("上海科技大学邮箱", "campus-mail", "packaged"),
        ("https://oa.shanghaitech.edu.cn/wui/main.jsp", "oa", "packaged"),
        ("上科大 SI100B Studio", "si100b-studio", "packaged"),
        ("EmotionBench", "si100b-studio", "packaged"),
        ("Hydro", "oj", "packaged"),
        ("OpenSIST", "opensist", "packaged"),
        ("形策", "egate", "packaged"),
        ("上科大 我的预约", "egate", "packaged"),
        ("学期成绩", "eams", "packaged"),
        ("评教待办", "eams", "packaged"),
        ("作业总览", "deadlines", "packaged"),
        ("EPAN", "epan", "packaged"),
        ("上科大网盘", "epan", "packaged"),
        ("https://epan.shanghaitech.edu.cn/v/list/self", "epan", "packaged"),
        ("课程回放", "replay", "packaged"),
        ("ELRC", "replay", "packaged"),
        ("https://elrc.shanghaitech.edu.cn/learn/videoreview", "replay", "packaged"),
    ):
        result = run(ROUTE, "--platform", alias)
        assert result.returncode == 0, result.stderr
        row = json.loads(result.stdout)
        assert (row["id"], row["status"]) == (name, status)

    result = run(ROUTE, "--platform", "an unknown site mentioning OA")
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "unsupported"


def test_installed_pack_contains_runnable_router_and_preserves_local_extras(tmp_path):
    extra = tmp_path / "skd-campus" / "local-note.txt"
    extra.parent.mkdir()
    extra.write_text("personal note", encoding="utf-8")
    result = run(INSTALL, "--list")
    assert result.returncode == 0, result.stderr
    names = result.stdout.splitlines()

    result = run(INSTALL, "--target", "codex", "--dest", str(tmp_path))
    assert result.returncode == 0, result.stderr
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(names)
    assert extra.read_text(encoding="utf-8") == "personal note"
    installed_router = tmp_path / "skd-campus" / "scripts/route.py"
    result = run(installed_router, "--platform", "Piazza")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["skill"] == "skd-piazza-content"

    result = run(installed_router, "--platform", "SI100B")
    studio = json.loads(result.stdout)
    assert (studio["skill"], studio["auth"]) == ("skd-si100b-studio", "agent_token")
    assert run(tmp_path / studio["skill"] / "scripts/studio.py", "--help").returncode == 0
    for filename in ("studio_adapter.py", "example_train.py", "export_onnx.py"):
        assert (tmp_path / studio["skill"] / "assets" / filename).is_file()
    assert (tmp_path / studio["skill"] / "references/training-contract.md").is_file()
    result = run(installed_router, "--platform", "SI100B", "--action", "submit")
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "unsupported"
