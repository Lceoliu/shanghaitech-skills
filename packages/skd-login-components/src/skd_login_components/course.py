"""EAMS course, timetable, exam, and catalog helpers."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from hashlib import md5
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from bs4 import BeautifulSoup

from skd_login.core import SKDLoginClient

COURSE_CATALOG_URL = "https://eams.shanghaitech.edu.cn/eams/courseSearchOther!search.action"
COURSE_TABLE_URL = "https://eams.shanghaitech.edu.cn/eams/courseTableForStd.action"
COURSE_TABLE_DATA_URL = (
    "https://eams.shanghaitech.edu.cn/eams/courseTableForStd!courseTable.action"
)
EXAM_PAGE_URL = "https://eams.shanghaitech.edu.cn/eams/stdExamTable.action"
EXAM_TABLE_URL = "https://eams.shanghaitech.edu.cn/eams/stdExamTable!examTable.action"
EXAM_INNER_INDEX_URL = "https://eams.shanghaitech.edu.cn/eams/stdExamTable!innerIndex.action"
DEFAULT_CATALOG_PAGE_SIZE = 1000
CLASS_PERIOD_MINUTES = 45
CLASS_TIME = [
    (8, 15),
    (9, 10),
    (10, 15),
    (11, 10),
    (13, 0),
    (13, 55),
    (15, 0),
    (15, 55),
    (16, 50),
    (18, 0),
    (18, 55),
    (19, 50),
    (20, 45),
]
WEEKDAY_LABELS = {
    1: "Mon",
    2: "Tue",
    3: "Wed",
    4: "Thu",
    5: "Fri",
    6: "Sat",
    7: "Sun",
}


@dataclass(frozen=True)
class CourseTimetableEntry:
    id: str
    course_id: str
    course_code: str
    course_name: str
    teacher_name: str
    room_name: str
    weeks_mask: str
    valid_weeks: tuple[int, ...]
    valid_weeks_label: str
    weekday: int
    weekday_label: str
    start_unit: int
    end_unit: int
    unit_label: str
    start_time: str
    end_time: str
    time_label: str
    task_id: str | None = None


@dataclass(frozen=True)
class CourseTimetableSnapshot:
    fetched_at: int
    academic_year: int | None
    unit_count: int
    entry_count: int
    max_week: int
    entries: tuple[CourseTimetableEntry, ...]
    semester_label: str | None = None
    export_requires_first_monday: bool = True


@dataclass(frozen=True)
class CourseCatalogEntry:
    course_id: str
    name_zh: str
    name_en: str | None = None
    education_level: str | None = None
    credits: str | None = None
    total_hours: str | None = None
    weeks: str | None = None
    weekly_hours: str | None = None
    department: str | None = None
    owners: tuple[str, ...] = ()
    teachers: tuple[str, ...] = ()
    syllabus_id: str | None = None
    course_info_path: str | None = None
    syllabus_print_path: str | None = None


@dataclass(frozen=True)
class CourseCatalogSnapshot:
    fetched_at: int
    source_url: str
    total_count: int
    entry_count: int
    page_size: int
    page_count: int
    entries: tuple[CourseCatalogEntry, ...]
    current_term_discernible: bool = False


@dataclass(frozen=True)
class CourseExamBatchOption:
    id: str
    name: str
    selected: bool = False


@dataclass(frozen=True)
class CourseExamItem:
    id: str
    course_serial_number: str
    course_name: str
    exam_type: str | None = None
    exam_date: str | None = None
    exam_schedule: str | None = None
    exam_location: str | None = None
    exam_status: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class CourseExamSnapshot:
    fetched_at: int
    semester_id: str | None
    exam_batch_id: str | None
    exam_batch_name: str | None
    tutor_redirect_student_id: str | None
    available_exam_batches: tuple[CourseExamBatchOption, ...]
    item_count: int
    items: tuple[CourseExamItem, ...]


def fetch_course_timetable(
    client: SKDLoginClient,
    *,
    ensure_session: bool = True,
) -> CourseTimetableSnapshot:
    """Fetch the current EAMS timetable for the logged-in student."""

    if ensure_session and not client.ensure_logged_in():
        raise RuntimeError("CAS/EAMS session is not available for course table access.")

    page_response = client.session.get(COURSE_TABLE_URL, timeout=client.timeout)
    _ensure_eams_html(page_response.text, page_response.status_code)
    table_id = extract_course_table_id(page_response.text)

    table_response = client.session.post(
        COURSE_TABLE_DATA_URL,
        params={
            "ignoreHead": "1",
            "setting.kind": "std",
            "startWeek": "",
            "semester.id": "",
            "ids": table_id,
            "tutorRedirectstudentId": table_id,
        },
        timeout=client.timeout,
    )
    _ensure_eams_html(table_response.text, table_response.status_code)
    script_text = extract_course_table_script(table_response.text)
    academic_year, unit_count, cells = parse_course_table_script(script_text)
    return normalize_course_timetable(academic_year, unit_count, cells)


def fetch_course_catalog(
    client: SKDLoginClient,
    *,
    page_size: int = DEFAULT_CATALOG_PAGE_SIZE,
    max_pages: int | None = None,
    ensure_session: bool = True,
) -> CourseCatalogSnapshot:
    """Fetch and parse EAMS course catalog pages.

    The EAMS catalog is a server-rendered page whose table HTML can be parsed
    directly after login.  ``max_pages`` is useful for lightweight previews.
    """

    if ensure_session and not client.ensure_logged_in():
        raise RuntimeError("CAS/EAMS session is not available for course catalog access.")

    initial = client.session.get(COURSE_CATALOG_URL, timeout=client.timeout)
    _ensure_eams_html(initial.text, initial.status_code)
    _, _, total_count = extract_course_catalog_page_meta(initial.text)

    effective_page_size = min(max(1, page_size), max(total_count, 1))
    page_count = max(1, math.ceil(total_count / effective_page_size))
    if max_pages is not None:
        page_count = min(page_count, max(1, max_pages))

    entries: list[CourseCatalogEntry] = []
    for page_no in range(1, page_count + 1):
        response = client.session.post(
            COURSE_CATALOG_URL,
            data={
                "pageNo": str(page_no),
                "pageSize": str(effective_page_size),
            },
            timeout=client.timeout,
        )
        _ensure_eams_html(response.text, response.status_code)
        entries.extend(parse_course_catalog_rows(response.text))

    return CourseCatalogSnapshot(
        fetched_at=_utc_timestamp(),
        source_url=COURSE_CATALOG_URL,
        total_count=total_count,
        entry_count=len(entries),
        page_size=effective_page_size,
        page_count=page_count,
        entries=tuple(entries),
    )


def fetch_course_exams(
    client: SKDLoginClient,
    *,
    semester_id: str | None = None,
    exam_batch_id: str | None = None,
    ensure_session: bool = True,
) -> CourseExamSnapshot:
    """Fetch EAMS exam schedule for the logged-in student."""

    if ensure_session and not client.ensure_logged_in():
        raise RuntimeError("CAS/EAMS session is not available for exam access.")

    shell = client.session.get(EXAM_PAGE_URL, timeout=client.timeout)
    shell_html = _ensure_eams_html(shell.text, shell.status_code)
    (
        default_semester_id,
        default_exam_batch_id,
        tutor_redirect_student_id,
        available_exam_batches,
    ) = extract_exam_context(shell_html)

    applied_batch_id = (exam_batch_id or default_exam_batch_id or "").strip()
    applied_semester_id = (semester_id or default_semester_id or "").strip() or None
    if not applied_batch_id:
        return CourseExamSnapshot(
            fetched_at=_utc_timestamp(),
            semester_id=applied_semester_id,
            exam_batch_id=None,
            exam_batch_name=None,
            tutor_redirect_student_id=tutor_redirect_student_id,
            available_exam_batches=available_exam_batches,
            item_count=0,
            items=(),
        )
    if not tutor_redirect_student_id:
        raise RuntimeError("Unable to determine EAMS student redirect id.")
    if available_exam_batches and applied_batch_id not in {item.id for item in available_exam_batches}:
        raise ValueError("Unknown exam batch id for current EAMS page.")

    selected_batches = tuple(
        CourseExamBatchOption(item.id, item.name, item.id == applied_batch_id)
        for item in available_exam_batches
    )
    table_html = load_exam_table_html(
        client,
        semester_id=applied_semester_id,
        exam_batch_id=applied_batch_id,
        tutor_redirect_student_id=tutor_redirect_student_id,
    )
    items = tuple(parse_exam_items(table_html))
    selected = next((item for item in selected_batches if item.selected), None)
    return CourseExamSnapshot(
        fetched_at=_utc_timestamp(),
        semester_id=applied_semester_id,
        exam_batch_id=applied_batch_id,
        exam_batch_name=selected.name if selected else None,
        tutor_redirect_student_id=tutor_redirect_student_id,
        available_exam_batches=selected_batches,
        item_count=len(items),
        items=items,
    )


def export_timetable_ics(
    snapshot: CourseTimetableSnapshot,
    *,
    first_monday: date,
    calendar_name: str | None = None,
) -> str:
    """Render a course timetable snapshot as a VCALENDAR string."""

    if first_monday.weekday() != 0:
        raise ValueError("first_monday must be a Monday date.")
    if not snapshot.entries:
        raise ValueError("No course timetable entries available for export.")

    cal_name = (
        calendar_name
        or snapshot.semester_label
        or f"ShanghaiTech Timetable {snapshot.academic_year or ''}".strip()
    )
    runtime = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "METHOD:PUBLISH",
        "VERSION:2.0",
        f"X-WR-CALNAME:{_escape_ics_text(cal_name)}",
        "X-WR-TIMEZONE:Asia/Shanghai",
        "PRODID:-//skd-login//Course Timetable//EN",
        "CALSCALE:GREGORIAN",
        "BEGIN:VTIMEZONE",
        "TZID:Asia/Shanghai",
        "X-LIC-LOCATION:Asia/Shanghai",
        "BEGIN:STANDARD",
        "TZOFFSETFROM:+0800",
        "TZOFFSETTO:+0800",
        "TZNAME:CST",
        "DTSTART:19700101T000000",
        "END:STANDARD",
        "END:VTIMEZONE",
    ]

    for entry in snapshot.entries:
        for week in entry.valid_weeks:
            class_date = first_monday + timedelta(days=(week - 1) * 7 + (entry.weekday - 1))
            start_hour, start_minute = map(int, entry.start_time.split(":"))
            end_hour, end_minute = map(int, entry.end_time.split(":"))
            start_dt = datetime.combine(class_date, time(start_hour, start_minute))
            end_dt = datetime.combine(class_date, time(end_hour, end_minute))
            uid = md5(f"{entry.id}:{week}:{entry.start_time}".encode("utf-8")).hexdigest()
            description = f"{entry.course_name} {entry.teacher_name} - Week {week}"
            lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"DTEND;TZID=Asia/Shanghai:{end_dt.strftime('%Y%m%dT%H%M%S')}",
                    f"DESCRIPTION:{_escape_ics_text(description)}",
                    f"UID:{uid}",
                    f"DTSTAMP:{runtime}",
                    f"URL;VALUE=URI:",
                    f"SUMMARY:{_escape_ics_text(entry.course_name)}",
                    f"DTSTART;TZID=Asia/Shanghai:{start_dt.strftime('%Y%m%dT%H%M%S')}",
                    f"LOCATION:{_escape_ics_text(entry.room_name)}",
                    f"CATEGORIES:ShanghaiTech,{_escape_ics_text(entry.teacher_name)},skd-login",
                    "BEGIN:VALARM",
                    "ACTION:AUDIO",
                    "TRIGGER:-PT10M",
                    "END:VALARM",
                    "END:VEVENT",
                ]
            )

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)


def write_timetable_ics(
    snapshot: CourseTimetableSnapshot,
    path: str | Path,
    *,
    first_monday: date,
    calendar_name: str | None = None,
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        export_timetable_ics(
            snapshot,
            first_monday=first_monday,
            calendar_name=calendar_name,
        ),
        encoding="utf-8",
    )
    return target


def extract_course_table_id(page_html: str) -> str:
    match = re.search(r'bg\.form\.addInput\(form,"ids","(\d+)"\)', page_html)
    if not match:
        raise RuntimeError("Unable to locate the EAMS course table id.")
    return match.group(1)


def extract_course_table_script(table_html: str) -> str:
    soup = BeautifulSoup(table_html, "html.parser")
    for script in soup.find_all("script"):
        text = script.get_text()
        if "new CourseTable(" in text and "var unitCount" in text:
            return text
    raise RuntimeError("Unable to locate the EAMS course table script payload.")


def parse_course_table_script(
    script_text: str,
) -> tuple[int | None, int, list[list[dict[str, str | None]]]]:
    meta_match = re.search(
        r"var\s+table0\s*=\s*new\s+CourseTable\((?P<year>\d+),(?P<cell_count>\d+)\);\s*"
        r"var\s+unitCount\s*=\s*(?P<unit_count>\d+);",
        script_text,
    )
    if not meta_match:
        raise RuntimeError("Unexpected EAMS course table script format.")

    academic_year = int(meta_match.group("year"))
    cell_count = int(meta_match.group("cell_count"))
    unit_count = int(meta_match.group("unit_count"))
    cells: list[list[dict[str, str | None]]] = [[] for _ in range(cell_count)]

    blocks = [block for block in script_text.split("var teachers = ") if "new TaskActivity(" in block]
    for block in blocks:
        act_teachers_match = re.search(r"var\s+actTeachers\s*=\s*(\[[\s\S]*?\]);", block)
        teacher_names = []
        if act_teachers_match:
            teacher_names = re.findall(r'name:"([^"]+)"', act_teachers_match.group(1))

        activity_match = re.search(
            r'activity\s*=\s*new\s+TaskActivity\('
            r"actTeacherId\.join\(','\),"
            r"actTeacherName\.join\(','\),"
            r'"(?P<course_id>[^"]*)",'
            r'"(?P<course_name>[^"]*)",'
            r'"(?P<room_id>[^"]*)",'
            r'"(?P<room_name>[^"]*)",'
            r'"(?P<weeks_mask>[01]+)",'
            r"(?P<task_id>null|\"[^\"]*\")",
            block,
            re.S,
        )
        if not activity_match:
            continue

        indexes = re.findall(r"index\s*=\s*(\d+)\*unitCount\+(\d+);", block)
        if not indexes:
            continue

        activity = {
            "teacher_name": ",".join(teacher_names) if teacher_names else "Unknown",
            "course_id": activity_match.group("course_id"),
            "course_name": activity_match.group("course_name"),
            "room_name": activity_match.group("room_name"),
            "weeks_mask": activity_match.group("weeks_mask"),
            "task_id": _decode_task_id(activity_match.group("task_id")),
        }

        for weekday_index_str, unit_index_str in indexes:
            cell_index = int(weekday_index_str) * unit_count + int(unit_index_str)
            if 0 <= cell_index < len(cells):
                cells[cell_index].append(activity.copy())

    return academic_year, unit_count, cells


def normalize_course_timetable(
    academic_year: int | None,
    unit_count: int,
    cells: list[list[dict[str, str | None]]],
) -> CourseTimetableSnapshot:
    merged_entries: list[dict[str, Any]] = []
    last_entry_index_by_key: dict[tuple[Any, ...], int] = {}

    for cell_index, activities in enumerate(cells):
        weekday = cell_index // unit_count + 1
        unit = cell_index % unit_count + 1

        for activity in activities:
            merge_key = (
                weekday,
                activity["course_id"],
                activity["course_name"],
                activity["teacher_name"],
                activity["room_name"],
                activity["weeks_mask"],
                activity["task_id"],
            )
            previous_index = last_entry_index_by_key.get(merge_key)
            if previous_index is not None and merged_entries[previous_index]["end_unit"] + 1 == unit:
                merged_entries[previous_index]["end_unit"] = unit
                continue

            merged_entries.append(
                {
                    **activity,
                    "weekday": weekday,
                    "start_unit": unit,
                    "end_unit": unit,
                }
            )
            last_entry_index_by_key[merge_key] = len(merged_entries) - 1

    entries: list[CourseTimetableEntry] = []
    max_week = 0
    for item in merged_entries:
        valid_weeks = tuple(_weeks_from_mask(str(item["weeks_mask"])))
        if valid_weeks:
            max_week = max(max_week, valid_weeks[-1])
        start_unit = int(item["start_unit"])
        end_unit = int(item["end_unit"])
        start_time = _format_clock(start_unit)
        end_time = _format_end_clock(end_unit)
        stable_key = (
            f'{item["course_id"]}:{item["weekday"]}:{start_unit}:{end_unit}:'
            f'{item["room_name"]}:{item["weeks_mask"]}:{item["teacher_name"]}'
        )
        entries.append(
            CourseTimetableEntry(
                id=str(uuid5(NAMESPACE_URL, stable_key)),
                course_id=str(item["course_id"]),
                course_code=normalize_course_code(str(item["course_id"] or "")),
                course_name=str(item["course_name"] or ""),
                teacher_name=str(item["teacher_name"] or ""),
                room_name=str(item["room_name"] or ""),
                weeks_mask=str(item["weeks_mask"] or ""),
                valid_weeks=valid_weeks,
                valid_weeks_label=_format_weeks_label(list(valid_weeks)),
                weekday=int(item["weekday"]),
                weekday_label=WEEKDAY_LABELS.get(int(item["weekday"]), "?"),
                start_unit=start_unit,
                end_unit=end_unit,
                unit_label=_format_unit_label(start_unit, end_unit),
                start_time=start_time,
                end_time=end_time,
                time_label=f"{start_time}-{end_time}",
                task_id=item["task_id"],
            )
        )

    ordered = sorted(entries, key=lambda entry: (entry.weekday, entry.start_unit, entry.course_name))
    return CourseTimetableSnapshot(
        fetched_at=_utc_timestamp(),
        academic_year=academic_year,
        unit_count=unit_count,
        entry_count=len(ordered),
        max_week=max_week,
        entries=tuple(ordered),
    )


def extract_course_catalog_page_meta(page_html: str) -> tuple[int, int, int]:
    match = re.search(r"pageInfo\((\d+),(\d+),(\d+)\)", page_html)
    if not match:
        raise RuntimeError("Unable to locate EAMS course catalog page metadata.")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def parse_course_catalog_rows(page_html: str) -> list[CourseCatalogEntry]:
    soup = BeautifulSoup(page_html, "lxml")
    entries: list[CourseCatalogEntry] = []
    for row in soup.select("table.gridtable tbody tr"):
        cells = row.select("td")
        if len(cells) < 13:
            continue

        course_link = row.select_one('a[href*="courseSearchOther!info.action"]')
        print_link = row.select_one('a[href*="courseSearchOther!printInfo.action"]')
        course_info_path = course_link.get("href") if course_link else None
        syllabus_print_path = print_link.get("href") if print_link else None
        syllabus_id = None
        if course_info_path:
            syllabus_match = re.search(r"syllabusIds=(\d+)", course_info_path)
            if syllabus_match:
                syllabus_id = syllabus_match.group(1)

        entries.append(
            CourseCatalogEntry(
                course_id=" ".join(cells[1].stripped_strings),
                name_zh=" ".join(cells[2].stripped_strings),
                name_en=_non_empty(" ".join(cells[3].stripped_strings)),
                education_level=_non_empty(" ".join(cells[4].stripped_strings)),
                credits=_non_empty(" ".join(cells[5].stripped_strings)),
                total_hours=_non_empty(" ".join(cells[6].stripped_strings)),
                weeks=_non_empty(" ".join(cells[7].stripped_strings)),
                weekly_hours=_non_empty(" ".join(cells[8].stripped_strings)),
                department=_non_empty(" ".join(cells[9].stripped_strings)),
                owners=tuple(cells[10].stripped_strings),
                teachers=tuple(cells[11].stripped_strings),
                syllabus_id=syllabus_id,
                course_info_path=course_info_path,
                syllabus_print_path=syllabus_print_path,
            )
        )
    return entries


def extract_exam_context(
    page_html: str,
) -> tuple[str | None, str | None, str | None, tuple[CourseExamBatchOption, ...]]:
    soup = BeautifulSoup(page_html, "html.parser")

    options: list[CourseExamBatchOption] = []
    selected_batch_id: str | None = None
    exam_batch_select = soup.select_one("select#examBatchId")
    if exam_batch_select is not None:
        for option_tag in exam_batch_select.find_all("option"):
            option_id = _normalize_text(option_tag.get("value")) or ""
            option_name = _normalize_text(option_tag.get_text(" ", strip=True)) or option_id
            selected = option_tag.has_attr("selected")
            if selected and option_id:
                selected_batch_id = option_id
            options.append(CourseExamBatchOption(option_id, option_name, selected))
    if selected_batch_id is None and options:
        selected_batch_id = options[0].id
        options[0] = CourseExamBatchOption(options[0].id, options[0].name, True)

    tutor_redirect_student_id = None
    redirect_match = re.search(r"tutorRedirectstudentId=([^'\"&]+)", page_html)
    if redirect_match is None:
        redirect_match = re.search(
            r'bg\.form\.addInput\(form,"tutorRedirectstudentId","([^"]+)"\);',
            page_html,
        )
    if redirect_match:
        tutor_redirect_student_id = redirect_match.group(1).strip()

    semester_id = None
    semester_match = re.search(r'bg\.form\.addInput\(form,"semesterId","([^"]+)"\);', page_html)
    if semester_match:
        semester_id = semester_match.group(1).strip() or None
    if semester_id is None:
        semester_calendar_match = re.search(r'semesterCalendar\(\{[^}]*value:"([^"]+)"\}', page_html)
        if semester_calendar_match:
            semester_id = semester_calendar_match.group(1).strip() or None

    return semester_id, selected_batch_id, tutor_redirect_student_id, tuple(options)


def load_exam_table_html(
    client: SKDLoginClient,
    *,
    semester_id: str | None,
    exam_batch_id: str,
    tutor_redirect_student_id: str,
) -> str:
    payload = {
        "examBatch.id": exam_batch_id,
        "tutorRedirectstudentId": tutor_redirect_student_id,
    }
    if semester_id:
        payload["semesterId"] = semester_id

    inner = client.session.post(
        EXAM_INNER_INDEX_URL,
        data=payload,
        timeout=client.timeout,
    )
    _ensure_eams_html(inner.text, inner.status_code)

    response = client.session.get(
        EXAM_TABLE_URL,
        params={
            "examBatch.id": exam_batch_id,
            "tutorRedirectstudentId": tutor_redirect_student_id,
        },
        timeout=client.timeout,
    )
    return _ensure_eams_html(response.text, response.status_code)


def parse_exam_items(table_html: str) -> list[CourseExamItem]:
    soup = BeautifulSoup(table_html, "html.parser")
    tbody = soup.select_one("table.gridtable tbody")
    if tbody is None:
        raise RuntimeError("Unexpected EAMS exam table payload.")

    items: list[CourseExamItem] = []
    for row in tbody.find_all("tr", recursive=False):
        cells = [
            _normalize_text(cell.get_text(" ", strip=True))
            for cell in row.find_all("td", recursive=False)
        ]
        if len(cells) < 8:
            continue
        values = [cell or "" for cell in cells[:8]]
        stable_key = ":".join(values)
        items.append(
            CourseExamItem(
                id=str(uuid5(NAMESPACE_URL, md5(stable_key.encode("utf-8")).hexdigest())),
                course_serial_number=values[0],
                course_name=values[1],
                exam_type=cells[2],
                exam_date=cells[3],
                exam_schedule=cells[4],
                exam_location=cells[5],
                exam_status=cells[6],
                notes=cells[7],
            )
        )
    return items


def normalize_course_code(value: str) -> str:
    """Normalize free-form course ids into compact uppercase codes."""

    return re.sub(r"[^0-9A-Za-z]+", "", value or "").upper()


def _ensure_eams_html(text: str, status_code: int) -> str:
    if status_code != 200:
        raise RuntimeError(f"EAMS request failed: {status_code}")
    if "统一身份认证平台" in text and "authserver" in text:
        raise RuntimeError("CAS/EAMS session is not authorized for this EAMS page.")
    return text


def _decode_task_id(raw_value: str) -> str | None:
    normalized = raw_value.strip()
    if normalized == "null":
        return None
    if normalized.startswith('"') and normalized.endswith('"'):
        return normalized[1:-1]
    return normalized or None


def _weeks_from_mask(weeks_mask: str) -> list[int]:
    return [index + 1 for index, flag in enumerate(weeks_mask) if flag == "1"]


def _format_weeks_label(valid_weeks: list[int]) -> str:
    if not valid_weeks:
        return "-"

    ranges: list[str] = []
    start = valid_weeks[0]
    prev = valid_weeks[0]
    for current in valid_weeks[1:]:
        if current == prev + 1:
            prev = current
            continue
        ranges.append(f"{start}-{prev}" if start != prev else str(start))
        start = current
        prev = current
    ranges.append(f"{start}-{prev}" if start != prev else str(start))
    return f"Week {','.join(ranges)}"


def _format_unit_label(start_unit: int, end_unit: int) -> str:
    return f"P{start_unit}" if start_unit == end_unit else f"P{start_unit}-{end_unit}"


def _format_clock(unit: int) -> str:
    hour, minute = CLASS_TIME[unit - 1]
    return f"{hour:02d}:{minute:02d}"


def _format_end_clock(end_unit: int) -> str:
    hour, minute = CLASS_TIME[end_unit - 1]
    total_minutes = hour * 60 + minute + CLASS_PERIOD_MINUTES
    end_hour, end_minute = divmod(total_minutes, 60)
    return f"{end_hour:02d}:{end_minute:02d}"


def _normalize_text(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = re.sub(r"\s+", " ", value).strip()
    return normalized or None


def _non_empty(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _escape_ics_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def _utc_timestamp() -> int:
    return int(datetime.now(timezone.utc).timestamp())
