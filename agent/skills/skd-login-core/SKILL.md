---
name: skd-login-core
description: Set up or debug ShanghaiTech IDS/CAS authentication and authorized local session reuse with skd-login. For login only; use platform skills for course or portal data.
---

# skd-login-core

Use this skill when a task needs ShanghaiTech CAS/EAMS authentication, session
persistence, credential loading, captcha handling, or login-state validation.

Do not use this skill for course, Blackboard, Gradescope, portal, holiday, or
student-profile operations. Those require the `skd-login-components` package and
the `skd-login-components` skill.

## Install

```bash
pip install skd-login
```

Optional captcha backend:

```bash
pip install "skd-login[captcha]"
```

## Minimal Usage

For the Agent Pack, have the user run `python -m skd_login.accounts configure ids` in a local terminal once. The default IDS profile is reused automatically; use `SKD_IDS_PROFILE` to select another alias. Do not ask for passwords in chat.

```python
from skd_login.core import SKDLoginClient

client = SKDLoginClient(
    credential_path="user.secret",
    session_state_path="skd_session.json",
)
client.restore_or_login()
client.save_session_state()
client.close()
```

## Agent Rules

- Never write passwords into source files, docs, logs, or tests.
- Prefer `credential_path` or `SKD_USERNAME` / `SKD_PASSWORD`.
- Reuse `session_state_path`; do not repeatedly login.
- Run mocked tests by default.
- Use `pytest -q -m "not integration and not extras"` for core-only checks.
- If a task asks for campus service data, first check whether
  `skd-login-components` is installed. If not installed, tell the user the full
  component package is required.
