# skd-login

**上科大统一 Skills：** [总 README、安装方式和 12 平台支持范围](agent/README.md)。

ShanghaiTech CAS / EAMS login core for Python applications and agents.

The default package is intentionally small: it only handles login, session
persistence, credential loading/checking, captcha hooks, and thread-safe access.
Campus service integrations are published separately as `skd-login-components`.

## Install

From a clone or source archive, run these commands from the repository root:

```bash
python -m pip install -e ".[accounts]" -e ./packages/skd-login-components
```

For the Skills themselves, follow the [one-line Agent installation](agent/README.md#安装).
For development, add `dev` to the core extras. The core-only install is `python -m pip install -e .`.

## Core Usage

```python
from skd_login.core import SKDLoginClient

client = SKDLoginClient(
    credential_path="./user.secret",
    session_state_path="./skd_session.json",
)

client.restore_or_login()
print(client.get_student_info())
client.save_session_state()
client.close()
```

The top-level package also exports the same core symbols:

```python
from skd_login import SKDLoginClient, ThreadSafeClient
```

## Optional Components

Install `skd-login-components` before importing campus service modules:

```python
from skd_login.core import SKDLoginClient
from skd_login_components.course import fetch_course_timetable
from skd_login_components.blackboard import BlackboardClient

client = SKDLoginClient(credential_path="./user.secret")
client.restore_or_login()

timetable = fetch_course_timetable(client)
blackboard = BlackboardClient(client)
courses = blackboard.list_courses()
```

Component package boundaries:

| Package | Scope |
|---|---|
| `skd_login` | CAS/EAMS login core only |
| `skd_login_components.course` | EAMS timetable, exams, catalog, ICS |
| `skd_login_components.blackboard` | Blackboard courses, resources, files, DDL |
| `skd_login_components.gradescope` | Gradescope courses, assignments, DDL |
| `skd_login_components.deadlines` | Unified deadline dataclass, filters, ICS |
| `skd_login_components.portal` | egate-new service catalog and launch URLs |
| `skd_login_components.student_profile` | Full student profile via jbxxapp |
| `skd_login_components.holiday_registration` | Holiday leave registration |
| `skd_login_components.legacy_egate` | Legacy egate/xsfw helpers |

Agent-facing docs and installable skills live under `agent/`.

## Credentials

For Skills, [configure a local account once](agent/docs/install.md#首次配置账号) to use the OS credential store. The options below remain available for existing programmatic clients.

Credentials are resolved in this order:

1. Explicit `username` / `password`
2. `credential_path`
3. `SKD_USERNAME` / `SKD_PASSWORD`

Supported credential file formats:

```ini
[user_info]
username = your_id
password = your_password
```

```json
{"username": "your_id", "password": "your_password"}
```

```text
your_id
your_password
```

Never commit credential or session-state files.

## Captcha

Captcha solving is optional and pluggable:

```python
from skd_login.core import SKDLoginClient, default_ddddocr_solver

client = SKDLoginClient(
    credential_path="./user.secret",
    captcha_solver=default_ddddocr_solver(),
)
client.login()
```

## Testing

No test command below uses real credentials unless the `integration` marker is
explicitly selected and `SKD_USERNAME` / `SKD_PASSWORD` are set.

```bash
# Login core only
pytest -q -m "not integration and not extras"

# Core + component mocked tests
pytest -q -m "not integration"

# Real network/account tests
SKD_USERNAME=xxx SKD_PASSWORD=xxx pytest -q -m integration
```

## License

MIT
