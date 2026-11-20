import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from skd_login_components.personal_records import (
    EvaluationBrowserRequired, evaluation_workflow, fetch_evaluation_tasks,
    parse_evaluation_tasks, parse_grade_history, transcript_workflow,
)


EGATE_PATH = Path(__file__).resolve().parents[1] / "agent/skills/skd-egate/scripts/egate.py"
SPEC = importlib.util.spec_from_file_location("egate", EGATE_PATH)
EGATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EGATE)


def test_official_grade_history_preserves_term_and_school_gpa():
    html = """
    <table><thead><tr><th>学年度</th><th>学期</th><th>门数</th><th>获得学分数</th><th>平均绩点</th></tr></thead>
    <tbody><tr><td>2025-2026</td><td>1</td><td>2</td><td>4</td><td>3.80</td></tr>
    <tr><td colspan="5">累计</td></tr></tbody></table>
    <table><thead><tr><th><input></th><th></th></tr>
    <tr><th>学年学期</th><th>学期</th><th>课程代码</th><th>课程序号</th><th>课程名称</th><th>课程类别</th>
    <th>学分</th><th>总评成绩</th><th>最终</th><th>绩点</th></tr></thead><tbody>
    <tr><td>2025-2026</td><td>1</td><td>CS1</td><td>01</td><td>基础</td><td>必修</td><td>2</td><td>88</td><td>A-</td><td>3.7</td></tr>
    <tr><td>2025-2026</td><td>2</td><td>CS2</td><td>02</td><td>进阶</td><td>选修</td><td>2</td><td>92</td><td>A</td><td>4.0</td></tr>
    </tbody></table>
    """
    result = parse_grade_history(html, year="2025-2026", term="秋")
    assert result["semester_count"] == result["course_count"] == 1
    assert result["semesters"][0]["gpa"] == "3.80"
    course = result["courses"][0]
    assert (course["course_code"], course["final_grade"], course["grade_point"]) == ("CS1", "A-", "3.7")
    assert parse_grade_history(html, year="2024-2025")["course_count"] == 0
    with pytest.raises(RuntimeError, match="没有返回成绩"):
        parse_grade_history("<form>IDS</form>")


def test_evaluation_status_and_official_transcript_do_not_fabricate_results():
    data = {"data": [
        {"name": {"zh_CN": "评教甲"}, "courseName": '{"zh_CN":"样例课程"}', "answerFlg": "false",
         "isEnd": "0", "studentEditable": "1", "studentEndDate": "2026-11-29", "private": "ignored"},
        {"answerFlg": "1", "isEnd": 1}, {"answerFlg": 0, "isEnd": 1}, {},
    ]}
    rows = parse_evaluation_tasks(data, "midterm")
    assert [row["status"] for row in rows] == ["pending", "answered", "closed", "unknown"]
    assert rows[0]["course"] == "样例课程" and "private" not in rows[0]
    assert evaluation_workflow()["status"] == "browser_required"
    client = SimpleNamespace(timeout=1, session=SimpleNamespace(
        get=lambda *args, **kwargs: SimpleNamespace(status_code=403, url=evaluation_workflow()["entry_url"])))
    with pytest.raises(EvaluationBrowserRequired):
        fetch_evaluation_tasks(client)
    workflow = transcript_workflow("en", alumni=True)
    assert "毕业生" in workflow["steps"][1] and "英文" in workflow["steps"][2]
    assert workflow["eams_print_url"] is None


def test_shape_activity_schema_and_egate_workflows(capsys, monkeypatch):
    class Client:
        def __init__(self, **kwargs):
            pass

        def restore_or_login(self):
            return True

        def close(self):
            pass

    monkeypatch.setattr(EGATE, "SKDLoginClient", Client)
    monkeypatch.setattr(EGATE, "fetch_legacy_egate_lecture_count", lambda client: SimpleNamespace(
        current_semester_count=2, cumulative_count=21))
    assert EGATE.main(["--lecture-count"]) == 0
    no_requirement = json.loads(capsys.readouterr().out)
    assert no_requirement["current_semester_count"] == 2 and "remaining" not in no_requirement
    assert EGATE.main(["--lecture-count", "--required-total", "25"]) == 0
    assert json.loads(capsys.readouterr().out)["remaining"] == 4
    items = EGATE.read_activities({"datas": [{"HDMC": "已参加活动", "HDSJ": "2026-10-01", "WID": "private"}]})
    with pytest.raises(RuntimeError, match="有效"):
        EGATE.read_activities({"status":"403","datas":[]})
    assert items["items"][0] == {"title": "已参加活动", "date": "2026-10-01", "location": None, "attendance": None}
    for kind in ("activities", "leave", "cases", "room-availability", "reservations"):
        result = EGATE.browser_workflow(kind)
        assert result["status"] == "browser_workflow" and result["mode"] == kind
        assert result["entry_url"] == "https://egate-new.shanghaitech.edu.cn/blue/index.html#/"


def test_egate_service_lookup_uses_an_exact_unique_card(monkeypatch):
    def item(name, url, enabled=True):
        return SimpleNamespace(name=name, enabled=enabled, launch_url=lambda: url)

    expected = "https://egate-new.shanghaitech.edu.cn/simJump?item=fixture"
    second = SimpleNamespace(total=200, services=[item("学生请假", expected)])
    first = SimpleNamespace(total=200, services=[item("学生请假说明", "https://example.test/guide")])
    monkeypatch.setattr(EGATE, "fetch_portal_service_catalog", lambda *, page_number, page_size: (first, second)[page_number - 1])
    assert EGATE.resolve_service_card("学生请假") == expected
    first.services.append(item("学生请假", "https://egate-new.shanghaitech.edu.cn/simJump?item=other"))
    assert EGATE.resolve_service_card("学生请假") is None
