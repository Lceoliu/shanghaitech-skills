---
name: skd-login-components
description: Use skd-login-components when developing or debugging ShanghaiTech Python platform adapters. For ordinary course or portal lookups, prefer the matching user-facing platform skill.
---

# skd-login-components

Use this skill when a task needs optional ShanghaiTech campus service features:

- EAMS course timetable, exams, and catalog
- undergraduate EAMS training plans and official plan-completion status
- Blackboard courses, resources, files, and deadlines
- Gradescope assignments and deadlines
- egate-new portal service catalog
- student profile via jbxxapp
- holiday leave registration
- legacy egate/xsfw helpers

This skill depends on the core `skd-login` package.

## Install

```bash
pip install skd-login-components
```

Local development:

```bash
pip install -e packages/skd-login-components
```

## Usage Pattern

```python
from skd_login.core import SKDLoginClient
from skd_login_components.course import fetch_course_timetable

client = SKDLoginClient(
    credential_path="user.secret",
    session_state_path="skd_session.json",
)
client.restore_or_login()
timetable = fetch_course_timetable(client)
```

## Agent Rules

- First verify `skd-login-components` can be imported.
- If import fails, tell the user to install the full component package.
- Reuse an existing `SKDLoginClient`; do not create hidden repeated login flows.
- Treat list/query/fetch operations as read-only.
- Require explicit user confirmation before submit/save/update/delete/apply/scan
  operations.
- Do not run live integration tests unless the user explicitly approves it.
- Use `pytest -q -m "not integration"` for mocked core + component tests.

## Common Imports

```python
from skd_login_components.course import fetch_course_timetable, fetch_course_exams
from skd_login_components.curriculum import fetch_training_plan, fetch_plan_completion
from skd_login_components.blackboard import BlackboardClient
from skd_login_components.gradescope import fetch_gradescope_deadlines
from skd_login_components.deadlines import dedupe_deadlines, render_deadlines_ics
from skd_login_components.portal import fetch_portal_service_catalog
from skd_login_components.student_profile import fetch_student_profile
from skd_login_components.holiday_registration import fetch_open_holidays
```
