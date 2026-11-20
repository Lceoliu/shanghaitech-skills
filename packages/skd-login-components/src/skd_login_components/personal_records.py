"""Read the official EAMS history and evaluation task list for the current IDS user."""

import json
import re
from urllib.parse import urlsplit
from uuid import uuid4

from bs4 import BeautifulSoup

from .curriculum import EAMS_BASE_URL


GRADE_HISTORY = EAMS_BASE_URL + "teach/grade/course/person!historyCourseGrade.action"
EAMS_TRANSCRIPT = EAMS_BASE_URL + "teach/grade/transcript/stdPrinterApply.action"
EGATE_HOME = "https://egate-new.shanghaitech.edu.cn/blue/index.html#/"
TRANSCRIPT_GUIDE = "https://oaa.shanghaitech.edu.cn/2023/0724/c8996a1079783/page.htm"
EVALUATION_ORIGIN = "https://evaluation.shanghaitech.edu.cn"
EVALUATION_SSO = EVALUATION_ORIGIN + "/tqnmaep/sso/login"
EVALUATION_GUIDE = ("https://it.shanghaitech.edu.cn/_upload/article/files/6e/9f/"
                    "92392523437bba4aa7401d3bfa48/039d65d3-5bc9-439f-a653-3e5093a6049c.pdf")


class EvaluationBrowserRequired(RuntimeError):
    """The official site needs a signed-in interactive browser."""


def _fields(table):
    for heading in reversed(table.select("thead tr")):
        names = [cell.get_text(" ", strip=True) for cell in heading.find_all("th", recursive=False)]
        if any(names):
            return names
    return []


def _table_rows(table, headings):
    for row in table.select("tbody tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) == len(headings) and not any(cell.get("colspan") for cell in cells):
            yield dict(zip(headings, (cell.get_text(" ", strip=True) for cell in cells)))


def parse_grade_history(html, *, year=None, term=None):
    tables = BeautifulSoup(html, "html.parser").select("table")
    course_rows = None
    semester_rows = []
    for table in tables:
        keys = _fields(table)
        if {"课程代码", "课程名称", "学期"}.issubset(keys):
            course_rows = list(_table_rows(table, keys))
        if {"学年度", "学期", "平均绩点"}.issubset(keys):
            semester_rows = list(_table_rows(table, keys))
    if course_rows is None:
        raise RuntimeError("EAMS 没有返回成绩历史表；请检查 IDS 登录和教务权限。")

    terms = {"秋": "1", "春": "2", "夏": "3", "秋季": "1", "春季": "2", "夏季": "3"}

    def period(row):
        raw_year = row.get("学年度") or row.get("学年学期") or row.get("学年")
        raw_term = row["学期"]
        raw_year = re.sub(r"\s+", "", raw_year or "").replace("—", "-").replace("–", "-")
        return raw_year, raw_term

    def selected(academic_year, semester):
        return (not year or year == academic_year) and (not term or terms.get(term, term) == terms.get(semester, semester))

    semesters = []
    courses = []
    for row in semester_rows:
        academic_year, semester = period(row)
        if academic_year and semester and selected(academic_year, semester):
            semesters.append({"academic_year": academic_year, "term": semester,
                              "courses": row.get("门数"), "earned_credits": row.get("获得学分数"),
                              "gpa": row.get("平均绩点") or None})
    for row in course_rows:
        academic_year, semester = period(row)
        if row["课程代码"] and selected(academic_year, semester):
            courses.append({"academic_year": academic_year, "term": semester, "course_code": row["课程代码"],
                            "section": row.get("课程序号"), "course": row["课程名称"], "category": row.get("课程类别"),
                            "credits": row.get("学分"), "overall_grade": row.get("总评成绩"),
                            "final_grade": row.get("最终成绩") or row.get("最终"),
                            "grade_point": row.get("绩点") or row.get("成绩绩点")})
    return {"source": GRADE_HISTORY, "semester_count": len(semesters), "course_count": len(courses),
            "semesters": semesters, "courses": courses}


def fetch_grade_history(client, *, year=None, term=None):
    response = client.session.get(GRADE_HISTORY, timeout=client.timeout)
    response.raise_for_status()
    if urlsplit(response.url).hostname != "eams.shanghaitech.edu.cn":
        raise RuntimeError("EAMS 成绩页没有在已登录的教务系统中打开。")
    return parse_grade_history(response.text, year=year, term=term)


def transcript_workflow(language, alumni=False):
    service = "电子证明中心（毕业生）" if alumni else "电子证明中心"
    label = "成绩单（英文）" if language == "en" else "成绩单（中文）"
    steps = ["以游客身份进入 eGate" if alumni else "在已登录的 eGate 搜索电子证明中心",
             f"进入「{service}」", f"选择「{label}」，按界面下载电子签章 PDF"]
    return {"status": "browser_workflow", "operation": "official_transcript", "language": language,
            "entry_url": EGATE_HOME, "eams_print_url": None if alumni else EAMS_TRANSCRIPT,
            "guide_url": TRANSCRIPT_GUIDE, "steps": steps}


def evaluation_workflow():
    return {"status": "browser_required", "operation": "evaluation_tasks", "entry_url": EVALUATION_SSO,
            "guide_url": EVALUATION_GUIDE, "steps": ["使用同一浏览器的 IDS 会话打开评教管理系统",
            "进入「我的任务」，查看「未完成的任务」和「已完成的任务」",
            "按页面显示的已评、待评或已截止分组，记录任务、课程和开放截止时间"]}


def _label(value):
    if isinstance(value, str) and value.startswith("{"):
        value = json.loads(value)
    if isinstance(value, dict):
        return value.get("zh_CN") or value.get("en_US")
    return value.strip() or None if isinstance(value, str) else None


def _flag(value):
    if type(value) is bool:
        return value
    if value in (1, "1", "true", "True"):
        return True
    if value in (0, "0", "false", "False"):
        return False
    return None


def parse_evaluation_tasks(payload, kind):
    if isinstance(payload, dict):
        payload = next((payload[key] for key in ("data", "rows", "items", "result")
                        if isinstance(payload.get(key), list)), None)
    if not isinstance(payload, list) or not all(isinstance(row, dict) for row in payload):
        raise RuntimeError("评教系统没有返回可识别的任务列表。")
    items = []
    for row in payload:
        answered, closed, editable = (_flag(row.get(k)) for k in ("answerFlg", "isEnd", "studentEditable"))
        status = ("answered" if answered is True else "closed" if closed is True else
                  "pending" if editable is True and answered is False else
                  "not_open" if editable is False and closed is False and answered is False else "unknown")
        items.append({"kind": kind, "task": _label(row.get("name")), "course": _label(row.get("courseName")),
                      "year": row.get("year"), "term": row.get("termName"),
                      "opens_at": row.get("studentStartDate"), "closes_at": row.get("studentEndDate"),
                      "status": status})
    return items


def fetch_evaluation_tasks(client):
    # Reuse Better SKD's documented own-account task routes, not its submit or browser automation.
    entry = client.session.get(EVALUATION_SSO, timeout=client.timeout)
    target = urlsplit(entry.url)
    match = re.fullmatch(r"/tqnmaep/proj/xspj/module/query-answer/org/([A-Za-z0-9_-]+)/myTask/?", target.path)
    if entry.status_code == 403 or target.hostname != "evaluation.shanghaitech.edu.cn":
        raise EvaluationBrowserRequired
    entry.raise_for_status()
    if match is None:
        raise EvaluationBrowserRequired
    base = EVALUATION_ORIGIN + target.path.rstrip("/")
    groups = {}
    for kind, suffix, period in (("midterm", "undo", "null"), ("final", "endOfPeriod", "1")):
        result = client.session.get(f"{base}/{suffix}/getMyTask.json", params={"hash": str(uuid4())},
                                    headers={"X-Requested-With": "XMLHttpRequest",
                                             "Referer": f"{base}?lang=zh_CN&type={period}"}, timeout=client.timeout)
        if result.status_code == 403 or urlsplit(result.url).hostname != target.hostname:
            raise EvaluationBrowserRequired
        result.raise_for_status()
        groups[kind] = parse_evaluation_tasks(result.json(), kind)
    return groups
