# Components

Install first:

```bash
pip install skd-login-components
```

## Course

```python
from skd_login_components.course import fetch_course_timetable, fetch_course_exams

timetable = fetch_course_timetable(client)
exams = fetch_course_exams(client)
```

When EAMS has not published a current exam batch, `exams` is a successful empty
snapshot with `exam_batch_id=None`; it is not an authentication or parser error.

## Blackboard

```python
from skd_login_components.blackboard import BlackboardClient

bb = BlackboardClient(client)
courses = bb.list_courses()
deadlines = bb.fetch_deadlines()
```

## Undergraduate Curriculum

```python
from skd_login_components.curriculum import fetch_training_plan, fetch_plan_completion

plan = fetch_training_plan(client)
completion = fetch_plan_completion(client)
```

`completion` preserves the official EAMS requirement hierarchy and status. Use
it to explain unmet requirements rather than recomputing graduation eligibility.

## Gradescope

```python
from skd_login_components.gradescope import fetch_gradescope_deadlines

items = fetch_gradescope_deadlines(email, password)
```

## Unified Deadlines

```python
from skd_login_components.deadlines import dedupe_deadlines, render_deadlines_ics

items = dedupe_deadlines([*blackboard_items, *gradescope_items])
ics = render_deadlines_ics(items)
```

## Portal and xsfw Apps

```python
from skd_login_components.portal import fetch_portal_service_catalog
from skd_login_components.student_profile import fetch_student_profile
from skd_login_components.holiday_registration import fetch_open_holidays
```

Write operations require explicit confirmation.

## 从 Better SKD 提取的工作流

基于 Better SKD `47b6dd9` 的 NextDDL 输出结构与课程号规则，不引入 App 后台。

- `skd-deadlines` 复用本仓库的 `DeadlineItem` 和 ICS 渲染，把 E 云课堂、Blackboard、
  Gradescope、Hydro 与选定的 NextDDL 本地导出合并。旧导出里由状态反推的提交布尔值不可信。
- `skd-course-hub` 参考 `api/app/services/course_select/course_codes.py` 的课程号处理，
  将 CourseBench 和 iTechX 的公开结果按课程号补到现有课程快照。
- 本轮不搬 App 消息/推送、文件中转、内部目录同步、AI 代理、代评教或自动选课。地图仍单列待验公开接口。
