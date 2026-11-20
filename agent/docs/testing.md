# Testing

## Offline release checks

Run from the repository root without real account credentials. The first
pytest command is core-only; the second includes the mocked component tests.

```bash
python agent/scripts/validate_skill_layout.py
pytest -q -m "not integration and not extras"
pytest -q -m "not integration"
```

Check each platform's manifest route against its local skill or workflow and
expected authentication mode. Use synthetic fixtures for parsing, site-scoped
sessions, and missing or expired authorization. Never preserve real account
output, screenshots, personal records, or credentials in fixtures or logs.

## Public smoke checks

When explicitly selected, check a public landing page or course listing without
credentials or session cookies. A successful public smoke shows reachability,
not that protected features or authentication work.

## Authorized account smoke checks

Use an explicitly authorized test account and the correct platform binding.
Select only the relevant read-only smoke under the `integration` marker rather
than running the whole live suite. Reuse the platform session and limit checks
to sign-in and basic navigation. Stop at access-denied or verification prompts;
do not bypass them, open real personal records, or change school state (including
submissions, grades, and coursework). See [Security](security.md) for the login
limit and credential rules.

Record offline validation, public reachability, and authorized smoke outcomes
separately. Mark unrun checks as `not run`, not as passed.
