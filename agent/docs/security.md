# Security

## Credentials

- Do not write credentials into source files, docs, logs, screenshots, or test fixtures.
- Configure accounts locally via [the accounts CLI](install.md#首次配置账号).
  Metadata contains only the login name and endpoint; secrets stay in the
  native OS store. A missing/locked store must not fall back to plaintext.
  Explicit legacy IDS credentials/files still work; configured profiles
  take precedence over legacy environment variables.
- Never commit session state, cookie jars, or credential files.
- When testing with a real account, use one live login smoke at most unless the user explicitly approves more.

## Session Reuse

Reuse a valid `session_state_path` only for the same account and platform
instance. Never copy cookies or session tokens between platforms. Stop and ask
the user to complete an authentication challenge; do not bypass it or retry in a
loop.

- Blackboard, ecourse, egate-new, EAMS, and OA may use an authorized campus IDS
  sign-in only where the platform supports it. Campus sign-in is not a grant of
  access to every service; keep each service session separate.
- Piazza, Gradescope, campus mail and Hydro use separate local account bindings.
  Hydro binds each alias to the configured HTTPS site/route. Campus credentials
  are not a fallback for independent platforms.
- OpenSIST has a separate official browser session; the repository supports
  programming against a selected local snapshot, not exporting personal records.
  OA likewise uses its own authorized browser session following campus IDS.
- The CourseBench and iTechX routes access public pages only and do not use an
  authenticated session.
- OA is limited to personnel-directory entries visible to the authorized user.
  Return only fields needed for the lookup, such as name and department; do not
  export the directory or access HR records or workflows.

## Write Operations

Any operation that changes school state requires explicit user confirmation:

- holiday registration submit
- course selection
- activity scan/check-in
- profile mutation
- any endpoint whose name contains submit, save, update, delete, apply, scan

Read-only list/query/fetch operations do not need confirmation but still require
valid authorization.

## Network Tests

Use offline fixtures by default. Follow the opt-in smoke-test rules in
[Testing](testing.md) before making any live requests.
