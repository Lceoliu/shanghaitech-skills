"""Unit tests for optional EAMS course components."""

from __future__ import annotations

from datetime import date

import pytest

from skd_login_components.course import (
    CourseExamBatchOption,
    export_timetable_ics,
    extract_course_table_script,
    extract_course_catalog_page_meta,
    extract_exam_context,
    fetch_course_exams,
    normalize_course_timetable,
    parse_course_catalog_rows,
    parse_course_table_script,
    parse_exam_items,
)

pytestmark = pytest.mark.extras


def test_parse_and_normalize_course_table_script_merges_adjacent_units() -> None:
    script = """
    var table0 = new CourseTable(2025,91);
    var unitCount = 13;
    var teachers = [];
    var actTeachers = [{id:"1",name:"Prof A"}];
    activity = new TaskActivity(actTeacherId.join(','),actTeacherName.join(','),"SI100B","Intro to CS","R1","Room 101","110","T1");
    index = 0*unitCount+0;
    index = 0*unitCount+1;
    """
    academic_year, unit_count, cells = parse_course_table_script(script)
    snapshot = normalize_course_timetable(academic_year, unit_count, cells)

    assert snapshot.academic_year == 2025
    assert snapshot.entry_count == 1
    entry = snapshot.entries[0]
    assert entry.course_code == "SI100B"
    assert entry.course_name == "Intro to CS"
    assert entry.teacher_name == "Prof A"
    assert entry.weekday == 1
    assert entry.start_unit == 1
    assert entry.end_unit == 2
    assert entry.valid_weeks == (1, 2)
    assert entry.valid_weeks_label == "Week 1-2"


def test_extract_course_table_script_accepts_empty_current_timetable() -> None:
    html = """
    <script src="/eams/static/scripts/course/TaskActivity.js"></script>
    <script>
      var table0 = new CourseTable(2026,91);
      var unitCount = 13;
      fillTable(table0,7,13,0);
    </script>
    """

    script = extract_course_table_script(html)
    academic_year, unit_count, cells = parse_course_table_script(script)
    snapshot = normalize_course_timetable(academic_year, unit_count, cells)

    assert snapshot.academic_year == 2026
    assert snapshot.unit_count == 13
    assert snapshot.entry_count == 0


def test_export_timetable_ics() -> None:
    _, unit_count, cells = parse_course_table_script(
        """
        var table0 = new CourseTable(2025,91);
        var unitCount = 13;
        var teachers = [];
        var actTeachers = [{id:"1",name:"Prof A"}];
        activity = new TaskActivity(actTeacherId.join(','),actTeacherName.join(','),"SI100B","Intro","R1","Room 101","1",null);
        index = 0*unitCount+0;
        """
    )
    snapshot = normalize_course_timetable(2025, unit_count, cells)
    payload = export_timetable_ics(snapshot, first_monday=date(2026, 2, 23))

    assert "BEGIN:VCALENDAR" in payload
    assert "SUMMARY:Intro" in payload
    assert "DTSTART;TZID=Asia/Shanghai:20260223T081500" in payload


def test_parse_course_catalog_rows() -> None:
    html = """
    <script>pageInfo(1,20,1)</script>
    <table class="gridtable"><tbody><tr>
      <td>1</td><td>SI100B</td><td>Programming</td><td>Programming EN</td>
      <td>Undergraduate</td><td>4</td><td>64</td><td>16</td><td>4</td>
      <td>SIST</td><td>Alice<br>Bob</td><td>Prof A<br>Prof B</td>
      <td><a href="courseSearchOther!info.action?syllabusIds=123">info</a>
          <a href="courseSearchOther!printInfo.action?syllabusIds=123">print</a></td>
    </tr></tbody></table>
    """

    assert extract_course_catalog_page_meta(html) == (1, 20, 1)
    rows = parse_course_catalog_rows(html)
    assert len(rows) == 1
    assert rows[0].course_id == "SI100B"
    assert rows[0].name_zh == "Programming"
    assert rows[0].owners == ("Alice", "Bob")
    assert rows[0].teachers == ("Prof A", "Prof B")
    assert rows[0].syllabus_id == "123"


def test_extract_exam_context_and_parse_items() -> None:
    page = """
    <select id="examBatchId">
      <option value="10">Midterm</option>
      <option value="11" selected>Final</option>
    </select>
    <script>
      bg.form.addInput(form,"semesterId","2025-2026-2");
      var url = "x?tutorRedirectstudentId=20230001";
    </script>
    """
    semester_id, batch_id, redirect_id, options = extract_exam_context(page)
    assert semester_id == "2025-2026-2"
    assert batch_id == "11"
    assert redirect_id == "20230001"
    assert options == (
        CourseExamBatchOption("10", "Midterm", False),
        CourseExamBatchOption("11", "Final", True),
    )

    table = """
    <table class="gridtable"><tbody>
      <tr>
        <td>001</td><td>Programming</td><td>Final</td><td>2026-06-20</td>
        <td>09:00-11:00</td><td>Room 101</td><td>Published</td><td>Bring ID</td>
      </tr>
    </tbody></table>
    """
    items = parse_exam_items(table)
    assert len(items) == 1
    assert items[0].course_serial_number == "001"
    assert items[0].exam_location == "Room 101"


def test_fetch_course_exams_returns_empty_snapshot_without_current_batch() -> None:
    page = """
    <select id="examBatchId"></select>
    <script>
      bg.form.addInput(form,"semesterId","282");
      bg.form.addInput(form,"tutorRedirectstudentId","11817");
    </script>
    """

    class Response:
        status_code = 200
        text = page

    class Session:
        def get(self, _url, timeout):
            return Response()

    class Client:
        session = Session()
        timeout = 10

    snapshot = fetch_course_exams(Client(), ensure_session=False)

    assert snapshot.semester_id == "282"
    assert snapshot.exam_batch_id is None
    assert snapshot.tutor_redirect_student_id == "11817"
    assert snapshot.item_count == 0
    assert snapshot.items == ()
