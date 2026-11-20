"""Read-only undergraduate curriculum helpers for ShanghaiTech EAMS."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from skd_login.core import SKDLoginClient

EAMS_BASE_URL = "https://eams.shanghaitech.edu.cn/eams/"
MY_PLAN_URL = urljoin(EAMS_BASE_URL, "myPlan.action")
MY_PLAN_COMPLETION_URL = urljoin(EAMS_BASE_URL, "myPlanCompl.action")


@dataclass(frozen=True)
class TrainingPlanIdentity:
    raw_label: str
    education_level: str | None = None
    student_type: str | None = None
    department: str | None = None
    major: str | None = None
    version: str | None = None


@dataclass(frozen=True)
class TrainingPlanCourse:
    sequence: str | None
    course_code: str
    course_name: str
    credits: float | None
    recommended_terms: tuple[int, ...]
    required: bool | None
    department: str | None
    remarks: str | None
    group_path: tuple[str, ...]


@dataclass(frozen=True)
class TrainingPlanCourseReference:
    course_code: str
    course_name: str
    credits: float | None


@dataclass(frozen=True)
class CourseSubstitution:
    original: TrainingPlanCourseReference
    substitute: TrainingPlanCourseReference


@dataclass(frozen=True)
class TrainingPlanSnapshot:
    fetched_at: int
    source_url: str
    identity: TrainingPlanIdentity
    plan_document: str | None
    program_document_url: str | None
    course_count: int
    courses: tuple[TrainingPlanCourse, ...]
    substitutions: tuple[CourseSubstitution, ...]


@dataclass(frozen=True)
class PlanCompletionSummary:
    grade_year: str | None = None
    education_level: str | None = None
    student_type: str | None = None
    department: str | None = None
    major: str | None = None
    direction: str | None = None
    required_credits: float | None = None
    completed_credits: float | None = None
    earned_credits: float | None = None
    gpa: float | None = None
    audit_result: str | None = None
    audit_time: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class PlanCompletionItem:
    id: str
    kind: Literal["requirement", "course"]
    row_index: int
    parent_id: str | None
    depth: int
    path: tuple[str, ...]
    label: str
    sequence: str | None = None
    rule: str | None = None
    course_code: str | None = None
    course_name: str | None = None
    required_credits: float | None = None
    completed_credits: float | None = None
    earned_credits: float | None = None
    grade: str | None = None
    passed: bool | None = None
    status: str | None = None
    missing_credits: float | None = None
    missing_courses: int | None = None
    notes: str | None = None


@dataclass(frozen=True)
class PlanCompletionSnapshot:
    fetched_at: int
    source_url: str
    summary: PlanCompletionSummary
    item_count: int
    requirement_count: int
    course_count: int
    items: tuple[PlanCompletionItem, ...]
    requirements: tuple[PlanCompletionItem, ...]
    courses: tuple[PlanCompletionItem, ...]


def fetch_training_plan(
    client: SKDLoginClient,
    *,
    ensure_session: bool = True,
) -> TrainingPlanSnapshot:
    """Fetch the logged-in undergraduate student's EAMS training plan."""

    if ensure_session and not client.ensure_logged_in():
        raise RuntimeError("CAS/EAMS session is not available for training plan access.")

    response = client.session.get(MY_PLAN_URL, timeout=client.timeout)
    html = _ensure_eams_html(response.text, response.status_code)
    program_document_url = extract_program_document_url(html, base_url=response.url)
    plan_document = None
    if program_document_url:
        document_response = client.session.get(program_document_url, timeout=client.timeout)
        document_html = _ensure_eams_html(
            document_response.text,
            document_response.status_code,
        )
        plan_document = parse_plan_document(document_html)

    return parse_training_plan(
        html,
        source_url=response.url,
        fetched_at=_utc_timestamp(),
        plan_document=plan_document,
        program_document_url=program_document_url,
    )


def fetch_plan_completion(
    client: SKDLoginClient,
    *,
    ensure_session: bool = True,
) -> PlanCompletionSnapshot:
    """Fetch the official undergraduate EAMS plan-completion result."""

    if ensure_session and not client.ensure_logged_in():
        raise RuntimeError("CAS/EAMS session is not available for plan completion access.")

    response = client.session.get(MY_PLAN_COMPLETION_URL, timeout=client.timeout)
    html = _ensure_eams_html(response.text, response.status_code)
    return parse_plan_completion(
        html,
        source_url=response.url,
        fetched_at=_utc_timestamp(),
    )


def parse_training_plan(
    html: str,
    *,
    source_url: str = MY_PLAN_URL,
    fetched_at: int | None = None,
    plan_document: str | None = None,
    program_document_url: str | None = None,
) -> TrainingPlanSnapshot:
    """Parse the course table and substitutions from ``myPlan.action``."""

    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("table.planTable")
    if table is None:
        raise RuntimeError("Unable to locate the EAMS training-plan table.")

    courses: list[TrainingPlanCourse] = []
    for row in table.select("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        group_cells: list = []
        group_width = 0
        for cell in cells:
            if "group" not in (cell.get("class") or []):
                break
            group_cells.append(cell)
            group_width += int(cell.get("colspan") or 1)
            if group_width >= 5:
                break
        if group_width != 5:
            continue

        offset = len(group_cells)
        if len(cells) < offset + 17:
            continue
        course_code = _clean(cells[offset].get_text(" ", strip=True))
        raw_course_name = _clean(cells[offset + 1].get_text(" ", strip=True))
        if not course_code or not raw_course_name:
            continue

        sequence, course_name = _split_course_sequence(raw_course_name)
        recommended_terms = tuple(
            term
            for term, cell in enumerate(cells[offset + 3 : offset + 14], start=1)
            if _clean(cell.get_text(" ", strip=True))
        )
        required_text = _clean(cells[offset + 14].get_text(" ", strip=True))
        group_path = tuple(
            value
            for value in (
                _clean(cell.get_text(" ", strip=True)) for cell in group_cells
            )
            if value
        )
        courses.append(
            TrainingPlanCourse(
                sequence=sequence,
                course_code=course_code,
                course_name=course_name,
                credits=_number(cells[offset + 2].get_text(" ", strip=True)),
                recommended_terms=recommended_terms,
                required=_yes_no(required_text),
                department=_optional_text(cells[offset + 15].get_text(" ", strip=True)),
                remarks=_optional_text(cells[offset + 16].get_text(" ", strip=True)),
                group_path=group_path,
            )
        )

    substitutions = tuple(_parse_substitutions(soup))
    resolved_document_url = program_document_url or extract_program_document_url(
        html,
        base_url=source_url,
    )
    return TrainingPlanSnapshot(
        fetched_at=fetched_at if fetched_at is not None else _utc_timestamp(),
        source_url=source_url,
        identity=_parse_plan_identity(soup),
        plan_document=_optional_text(plan_document),
        program_document_url=resolved_document_url,
        course_count=len(courses),
        courses=tuple(courses),
        substitutions=substitutions,
    )


def parse_plan_completion(
    html: str,
    *,
    source_url: str = MY_PLAN_COMPLETION_URL,
    fetched_at: int | None = None,
) -> PlanCompletionSnapshot:
    """Parse EAMS' official flat completion table and preserve its hierarchy."""

    soup = BeautifulSoup(html, "html.parser")
    table = next(
        (
            item
            for item in soup.select("table.formTable")
            if "课程序号" in item.get_text(" ", strip=True)
            and "要求学分" in item.get_text(" ", strip=True)
        ),
        None,
    )
    if table is None:
        raise RuntimeError("Unable to locate the EAMS plan-completion table.")

    items: list[PlanCompletionItem] = []
    requirements: list[PlanCompletionItem] = []
    courses: list[PlanCompletionItem] = []
    stack: dict[int, PlanCompletionItem] = {}

    for row_index, row in enumerate(table.select("tr")):
        cells = row.find_all(["th", "td"], recursive=False)
        if not cells or _clean(cells[0].get_text(" ", strip=True)) == "序号":
            continue

        if len(cells) == 7 and int(cells[0].get("colspan") or 1) == 3:
            raw_title = _clean(cells[0].get_text(" ", strip=True))
            depth, sequence, label, rule = _parse_requirement_title(raw_title)
            for previous_depth in [value for value in stack if value >= depth]:
                del stack[previous_depth]
            parent = stack.get(depth - 1)
            path = (parent.path if parent else ()) + (label,)
            status = _optional_text(cells[5].get_text(" ", strip=True))
            item = PlanCompletionItem(
                id=f"requirement:{row_index}",
                kind="requirement",
                row_index=row_index,
                parent_id=parent.id if parent else None,
                depth=depth,
                path=path,
                label=label,
                sequence=sequence,
                rule=rule,
                required_credits=_number(cells[1].get_text(" ", strip=True)),
                completed_credits=_number(cells[2].get_text(" ", strip=True)),
                earned_credits=_number(cells[3].get_text(" ", strip=True)),
                passed=_completion_passed(status),
                status=status,
                missing_credits=_missing_credits(status),
                missing_courses=_missing_courses(status),
                notes=_optional_text(cells[6].get_text(" ", strip=True)),
            )
            stack[depth] = item
            requirements.append(item)
            items.append(item)
            continue

        if len(cells) < 9:
            continue
        course_code = _clean(cells[1].get_text(" ", strip=True))
        course_name = _clean(cells[2].get_text(" ", strip=True))
        if not course_code or not course_name:
            continue
        parent = stack[max(stack)] if stack else None
        passed_text = _optional_text(cells[7].get_text(" ", strip=True))
        item = PlanCompletionItem(
            id=f"course:{row_index}:{course_code}",
            kind="course",
            row_index=row_index,
            parent_id=parent.id if parent else None,
            depth=(parent.depth + 1) if parent else 0,
            path=(parent.path if parent else ()) + (course_name,),
            label=course_name,
            sequence=_optional_text(cells[0].get_text(" ", strip=True)),
            course_code=course_code,
            course_name=course_name,
            required_credits=_number(cells[3].get_text(" ", strip=True)),
            completed_credits=_number(cells[4].get_text(" ", strip=True)),
            earned_credits=_number(cells[5].get_text(" ", strip=True)),
            grade=_optional_text(cells[6].get_text(" ", strip=True)),
            passed=_yes_no(passed_text),
            status=passed_text,
            notes=_optional_text(cells[8].get_text(" ", strip=True)),
        )
        courses.append(item)
        items.append(item)

    return PlanCompletionSnapshot(
        fetched_at=fetched_at if fetched_at is not None else _utc_timestamp(),
        source_url=source_url,
        summary=_parse_completion_summary(soup),
        item_count=len(items),
        requirement_count=len(requirements),
        course_count=len(courses),
        items=tuple(items),
        requirements=tuple(requirements),
        courses=tuple(courses),
    )


def extract_program_document_url(html: str, *, base_url: str = MY_PLAN_URL) -> str | None:
    match = re.search(r"(/eams/myPlan!programDoc\.action\?[^\"']+)", html)
    return urljoin(base_url, match.group(1)) if match else None


def parse_plan_document(html: str) -> str | None:
    text = _clean(BeautifulSoup(html, "html.parser").get_text(" ", strip=True))
    return text or None


def _parse_plan_identity(soup: BeautifulSoup) -> TrainingPlanIdentity:
    node = soup.find(string=re.compile(r"专业培养计划\s*[（(]"))
    raw_label = _clean(node.parent.get_text(" ", strip=True)) if node else ""
    match = re.search(
        r"(本科|研究生)\s+(\S+)\s+(\S+)\s+(.+?)\s*专业培养计划\s*[（(]([^）)]+)",
        raw_label,
    )
    if not match:
        return TrainingPlanIdentity(raw_label=raw_label)
    return TrainingPlanIdentity(
        raw_label=raw_label,
        education_level=match.group(1),
        student_type=match.group(2),
        department=match.group(3),
        major=_clean(match.group(4)),
        version=_clean(match.group(5)),
    )


def _parse_substitutions(soup: BeautifulSoup) -> list[CourseSubstitution]:
    table = next(
        (
            item
            for item in soup.select("table.gridtable")
            if "替代课程" in item.get_text(" ", strip=True)
        ),
        None,
    )
    if table is None:
        return []
    result: list[CourseSubstitution] = []
    for row in table.select("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        if len(cells) < 3 or _clean(cells[0].get_text(" ", strip=True)) == "序号":
            continue
        original = _parse_course_reference(cells[1].get_text(" ", strip=True))
        substitute = _parse_course_reference(cells[2].get_text(" ", strip=True))
        if original and substitute:
            result.append(CourseSubstitution(original=original, substitute=substitute))
    return result


def _parse_course_reference(value: str) -> TrainingPlanCourseReference | None:
    text = _clean(value)
    match = re.match(r"(\S+)\s+(.+?)\s*[（(]([\d.]+)[）)]$", text)
    if not match:
        return None
    return TrainingPlanCourseReference(
        course_code=match.group(1),
        course_name=_clean(match.group(2)),
        credits=_number(match.group(3)),
    )


def _parse_completion_summary(soup: BeautifulSoup) -> PlanCompletionSummary:
    table = soup.select_one("table.infoTable")
    values: dict[str, str] = {}
    if table:
        for row in table.select("tr"):
            cells = row.find_all(["th", "td"], recursive=False)
            for index in range(0, len(cells) - 1, 2):
                key = _clean(cells[index].get_text(" ", strip=True)).rstrip(":：")
                value = _clean(cells[index + 1].get_text(" ", strip=True))
                if key:
                    values[key] = value

    credits = [
        _number(value)
        for value in re.split(r"\s*/\s*", values.get("要求学分/完成学分/实修学分", ""))
    ]
    while len(credits) < 3:
        credits.append(None)
    return PlanCompletionSummary(
        grade_year=_optional_text(values.get("年级")),
        education_level=_optional_text(values.get("学历层次")),
        student_type=_optional_text(values.get("学生类别")),
        department=_optional_text(values.get("院系")),
        major=_optional_text(values.get("专业/专业方向")),
        direction=_optional_text(values.get("选择方向")),
        required_credits=credits[0],
        completed_credits=credits[1],
        earned_credits=credits[2],
        gpa=_number(values.get("GPA")),
        audit_result=_optional_text(values.get("审核结果")),
        audit_time=_optional_text(values.get("审核时间")),
        note=_optional_text(values.get("备注")),
    )


def _parse_requirement_title(value: str) -> tuple[int, str | None, str, str | None]:
    text = _clean(value)
    match = re.match(r"^([一二三四五六七八九十]+)\s+(.+)$", text)
    if match:
        depth, sequence, body = 0, match.group(1), match.group(2)
    else:
        match = re.match(r"^[（(]([一二三四五六七八九十]+)[）)]\s*(.+)$", text)
        if match:
            depth, sequence, body = 1, match.group(1), match.group(2)
        else:
            match = re.match(r"^(\d+(?:\.\d+)*)\s+(.+)$", text)
            if match:
                sequence = match.group(1)
                depth = 2 + sequence.count(".")
                body = match.group(2)
            else:
                depth, sequence, body = 0, None, text
    label, rule = _split_requirement_rule(body)
    return depth, sequence, label, rule


def _split_requirement_rule(value: str) -> tuple[str, str | None]:
    match = re.match(r"^(.+?)\s*[（(](.+)[）)]$", value)
    if not match:
        return _clean(value), None
    return _clean(match.group(1)), _clean(match.group(2))


def _split_course_sequence(value: str) -> tuple[str | None, str]:
    match = re.match(r"^(\d+)\s+(.+)$", value)
    if not match:
        return None, _clean(value)
    return match.group(1), _clean(match.group(2))


def _completion_passed(status: str | None) -> bool | None:
    if status == "是":
        return True
    if status == "否" or (status and "缺" in status):
        return False
    return None


def _missing_credits(status: str | None) -> float | None:
    match = re.search(r"缺\s*([\d.]+)\s*分", status or "")
    return _number(match.group(1)) if match else None


def _missing_courses(status: str | None) -> int | None:
    match = re.search(r"缺\s*(\d+)\s*门", status or "")
    return int(match.group(1)) if match else None


def _yes_no(value: str | None) -> bool | None:
    text = _clean(value or "")
    if text == "是":
        return True
    if text == "否":
        return False
    return None


def _number(value: str | None) -> float | None:
    text = _clean(value or "")
    if not text or text == "--":
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group(0)) if match else None


def _optional_text(value: str | None) -> str | None:
    text = _clean(value or "")
    return text or None


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\xa0", " ")).strip()


def _ensure_eams_html(text: str, status_code: int) -> str:
    if status_code != 200:
        raise RuntimeError(f"EAMS request failed: {status_code}")
    if "authserver/login" in text or "统一身份认证" in text:
        raise RuntimeError("CAS/EAMS session is not authorized for this EAMS page.")
    return text


def _utc_timestamp() -> int:
    return int(datetime.now(timezone.utc).timestamp())
