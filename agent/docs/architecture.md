# Architecture

`skd-login` is split into two runtime packages and one agent pack.

## Runtime Packages

`skd-login` is the default package. It contains only:

- CAS/EAMS login
- session persistence
- credential loading and validation
- captcha hooks
- thread-safe client wrapper

`skd-login-components` is optional. It contains campus service clients:

- EAMS course timetable, exams, catalog
- Blackboard courses, files, and deadlines
- Gradescope assignments and deadlines
- egate-new portal service catalog
- student profile, holiday registration, legacy egate

## Agent Pack

`agent/` is not imported at runtime. It contains:

- `agent/docs`: contracts and operational guidance
- `agent/skills`: installable skill directories
- `agent/scripts`: skill installation and validation helpers

The ShanghaiTech entrypoint is `skd-campus`. Its manifest maps school/platform
aliases to platform IDs, authentication mode, and an installed Skill or
explicit `planned` status. The router returns metadata only; it does not open
sites, use credentials, or perform any requested action. The installer reads
the same manifest, so planned entries are discoverable without installing
placeholder skills.

Keep each site's session and execution logic in its own adapter. Extend the
core only for campus authentication; external public sites or separate
accounts must not import or reuse IDS credentials. See the
[Agent Pack README](../README.md) for the supported operations.

## Dependency Direction

```text
agent docs/skills -> skd-login or skd-login-components
skd-login-components -> skd-login
skd-login -> no component imports
```

The core package must never import `skd_login_components`.
