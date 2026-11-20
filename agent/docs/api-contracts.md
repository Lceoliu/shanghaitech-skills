# API Contracts

## Core Package

Package: `skd-login`

Import:

```python
from skd_login.core import SKDLoginClient
```

Contract:

- `SKDLoginClient.restore_or_login()` establishes a reusable authenticated session.
- `SKDLoginClient.session` is a `requests.Session` shared with optional components.
- `SKDLoginClient.save_session_state()` persists cookies only by default.
- Core functions do not call campus service modules.

## Components Package

Package: `skd-login-components`

Contract:

- Component functions accept an existing `SKDLoginClient` when campus CAS auth is needed.
- Component functions should not silently create hidden login clients.
- Returned objects are dataclasses.
- Parsed fields are stable convenience fields.
- Raw upstream payloads are kept in `raw` where useful.
- Write operations must be separately named and documented.

## Deadlines

All deadline sources normalize to `DeadlineItem`:

```python
DeadlineItem(
    id="stable uuid",
    platform="blackboard",
    title="HW 1",
    course="CS 101",
    due=1781971140,
    updated_at=1781880000,
    status="Attemptable",
    url="https://...",
    submitted=False,
    raw={...},
)
```

Use `dedupe_deadlines`, `filter_deadlines`, and `render_deadlines_ics` for agent
workflows that merge Blackboard, Gradescope, and future sources.
