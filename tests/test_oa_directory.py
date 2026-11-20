import importlib.util
import json
import subprocess
import sys
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "agent/skills/skd-oa/scripts/oa_directory.py"
SPEC = importlib.util.spec_from_file_location("oa_directory", SCRIPT)
OA = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(OA)


def test_oa_entry_points_only_to_official_browser():
    run = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "entry"], capture_output=True, encoding="utf-8")
    assert run.returncode == 0
    row = json.loads(run.stdout)
    assert row["url"] == "https://oa.shanghaitech.edu.cn/wui/main.jsp"
    assert row["auth"] == "ids_browser"


def test_oa_requires_exact_name_and_disambiguates_without_exposing_other_fields(tmp_path):
    file = tmp_path / "directory.csv"
    file.write_text(
        "姓名,部门,办公邮箱,办公电话,手机,家庭住址\n"
        "测试同名,甲组,a@example.invalid,10001,测试手机甲,测试住址甲\n"
        "测试同名,乙组,b@example.invalid,10002,测试手机乙,测试住址乙\n",
        encoding="utf-8-sig",
    )
    assert OA.lookup(file, "测试")["status"] == "not_found"
    result = OA.lookup(file, "测试同名")
    assert result == {"source": "local_csv", "status": "ambiguous", "count": 2, "departments": ["乙组", "甲组"]}
    result = OA.lookup(file, "测试同名", "甲组")
    assert result["contact"] == {
        "name": "测试同名", "department": "甲组", "office_email": "a@example.invalid", "office_phone": "10001",
    }
