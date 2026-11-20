"""Unit tests for the undergraduate EAMS curriculum component."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from skd_login_components.curriculum import (
    MY_PLAN_COMPLETION_URL,
    MY_PLAN_URL,
    fetch_plan_completion,
    fetch_training_plan,
    parse_plan_completion,
    parse_training_plan,
)

pytestmark = pytest.mark.extras


PLAN_HTML = """
<div>本科&nbsp;普通本科生&nbsp;信息科学与技术学院&nbsp;计算机科学与技术<br>
  &nbsp;专业培养计划(2023)
</div>
<script>
  bg.ready(function(){bg.Go('/eams/myPlan!programDoc.action?tutorRedirectstudentId=42','target');});
</script>
<table class="planTable">
  <tr><td colspan="5" rowspan="2">分类</td><td rowspan="2">课程代码</td>
      <td rowspan="2">课程名称</td><td rowspan="2">学分</td>
      <td colspan="11">建议修读学期</td><td rowspan="2">是否必修</td>
      <td rowspan="2">开课院系</td><td rowspan="2">备注</td></tr>
  <tr><td>1</td><td>2</td><td>3</td><td>4</td><td>5</td><td>6</td>
      <td>7</td><td>8</td><td>9</td><td>10</td><td>11</td></tr>
  <tr>
    <td class="group">专业课程</td><td class="group">专业必修</td>
    <td class="group" colspan="3"></td><td>CS100</td>
    <td class="course">1 计算机编程</td><td>4</td>
    <td>√</td><td>√</td><td></td><td></td><td></td><td></td>
    <td></td><td></td><td></td><td></td><td></td>
    <td>是</td><td>信息学院</td><td>核心课</td>
  </tr>
  <tr>
    <td class="group">专业课程</td><td class="group">专业选修</td>
    <td class="group">专业方向必修</td><td class="group" colspan="2">人工智能方向</td>
    <td>CS181</td><td class="course">2 人工智能I</td><td>4</td>
    <td></td><td></td><td></td><td></td><td>√</td><td>√</td>
    <td></td><td></td><td></td><td></td><td></td>
    <td>否</td><td>信息学院</td><td></td>
  </tr>
</table>
<table class="gridtable">
  <tr><th>序号</th><th>原课程 课程代码、课程名称、学分</th>
      <th>替代课程 课程代码、课程名称、学分</th></tr>
  <tr><td>1</td><td>MATH1112 线性代数I (4)</td>
      <td>MATH1119 线性代数I（H） (4)</td></tr>
</table>
"""


COMPLETION_HTML = """
<table class="infoTable">
  <tr><td>年级:</td><td>2023</td><td>学历层次:</td><td>本科</td>
      <td>学生类别:</td><td>普通本科生</td></tr>
  <tr><td>院系:</td><td>信息科学与技术学院</td>
      <td>专业/专业方向:</td><td>计算机科学与技术</td></tr>
  <tr><td>要求学分/完成学分/实修学分:</td><td>140 / 102 / 102</td>
      <td>GPA:</td><td>3.54</td></tr>
  <tr><td>审核结果:</td><td>未通过 预审</td><td>审核时间:</td><td>2026-08-29</td></tr>
  <tr><td>选择方向:</td><td>人工智能方向</td></tr>
  <tr><td>备注:</td><td>该完成情况，不作为最终审核结果</td></tr>
</table>
<table class="formTable">
  <tr><td>序号</td><td>课程序号</td><td>课程名称</td><td>要求学分</td>
      <td>完成学分</td><td>实修学分</td><td>成绩</td><td>是否通过</td><td>备注</td></tr>
  <tr><td colspan="3">三 专业课程 (所有子项均应满足要求)</td>
      <td>58</td><td>36</td><td>36</td><td></td><td>缺22分 缺 2 门</td><td></td></tr>
  <tr><td colspan="3">(一) 专业必修</td>
      <td>24</td><td>18</td><td>18</td><td></td><td>缺6分 缺 1 门</td><td></td></tr>
  <tr><td>1</td><td>CS100</td><td>计算机编程</td><td>4</td><td>4</td>
      <td>4</td><td>A</td><td>是</td><td></td></tr>
  <tr><td colspan="3">1 专业方向必修 (所有子项至少一项满足要求)</td>
      <td>11</td><td>8</td><td>8</td><td></td><td>缺3分 缺 1 门</td><td></td></tr>
  <tr><td colspan="3">1.1 人工智能方向</td>
      <td>11</td><td>8</td><td>8</td><td></td><td>缺3分 缺 1 门</td><td></td></tr>
  <tr><td>1</td><td>CS181</td><td>人工智能I</td><td>4</td><td>4</td>
      <td>4</td><td>B</td><td>是</td><td>在读 学期：1</td></tr>
</table>
"""


def test_parse_training_plan() -> None:
    snapshot = parse_training_plan(
        PLAN_HTML,
        source_url=MY_PLAN_URL,
        fetched_at=123,
        plan_document="一. 培养目标 示例。",
    )

    assert snapshot.identity.education_level == "本科"
    assert snapshot.identity.department == "信息科学与技术学院"
    assert snapshot.identity.major == "计算机科学与技术"
    assert snapshot.identity.version == "2023"
    assert snapshot.course_count == 2
    assert snapshot.courses[0].course_code == "CS100"
    assert snapshot.courses[0].course_name == "计算机编程"
    assert snapshot.courses[0].group_path == ("专业课程", "专业必修")
    assert snapshot.courses[0].recommended_terms == (1, 2)
    assert snapshot.courses[0].required is True
    assert snapshot.courses[1].group_path[-1] == "人工智能方向"
    assert snapshot.substitutions[0].original.course_code == "MATH1112"
    assert snapshot.substitutions[0].substitute.course_code == "MATH1119"
    assert snapshot.plan_document == "一. 培养目标 示例。"


def test_parse_plan_completion_preserves_official_hierarchy() -> None:
    snapshot = parse_plan_completion(
        COMPLETION_HTML,
        source_url=MY_PLAN_COMPLETION_URL,
        fetched_at=456,
    )

    assert snapshot.summary.grade_year == "2023"
    assert snapshot.summary.required_credits == 140
    assert snapshot.summary.completed_credits == 102
    assert snapshot.summary.direction == "人工智能方向"
    assert snapshot.requirement_count == 4
    assert snapshot.course_count == 2

    top, required, direction_group, ai_group = snapshot.requirements
    assert top.depth == 0
    assert top.label == "专业课程"
    assert top.missing_credits == 22
    assert required.depth == 1
    assert required.parent_id == top.id
    assert direction_group.depth == 2
    assert direction_group.parent_id == required.id
    assert ai_group.depth == 3
    assert ai_group.parent_id == direction_group.id

    course = snapshot.courses[0]
    assert course.course_code == "CS100"
    assert course.parent_id == required.id
    assert course.path == ("专业课程", "专业必修", "计算机编程")
    assert course.passed is True


@dataclass
class _Response:
    text: str
    url: str
    status_code: int = 200


class _Session:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get(self, url: str, *, timeout: float) -> _Response:
        self.calls.append(url)
        if "programDoc" in url:
            return _Response("<div>培养目标 示例</div>", url)
        if url == MY_PLAN_COMPLETION_URL:
            return _Response(COMPLETION_HTML, url)
        return _Response(PLAN_HTML, url)


class _Client:
    timeout = 10.0

    def __init__(self) -> None:
        self.session = _Session()

    def ensure_logged_in(self) -> bool:
        return True


def test_fetch_curriculum_pages_uses_read_only_get_requests() -> None:
    client = _Client()

    plan = fetch_training_plan(client)  # type: ignore[arg-type]
    completion = fetch_plan_completion(client)  # type: ignore[arg-type]

    assert plan.course_count == 2
    assert completion.course_count == 2
    assert client.session.calls == [
        MY_PLAN_URL,
        "https://eams.shanghaitech.edu.cn/eams/myPlan!programDoc.action?tutorRedirectstudentId=42",
        MY_PLAN_COMPLETION_URL,
    ]
