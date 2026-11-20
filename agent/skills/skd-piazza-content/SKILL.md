---
name: skd-piazza-content
description: Read Piazza course posts and announcements as local text artifacts for AI agents. Use when the user provides Piazza credentials, a Piazza class URL or course query, and asks to check courses, search course posts, inspect TA/instructor answers, summarize announcements, or find requirements such as exam/project policies.
---

# SKD Piazza Content

Use this skill to convert Piazza course content into local text with minimal
live logins.

## Workflow

1. Prefer the locally configured Piazza profile. If using a legacy session file, reuse only that Piazza account's own `--session-state`.
2. List visible courses with `--list-courses` when the target course is unclear.
3. Select the course by `--course-url`, `--course-id`, or `--course-query`.
4. Run a bounded export with `--query` for the user's topic.
5. Read `matches.txt` first, then `announcements.txt`, then `posts.txt`.
6. Use `posts.jsonl` only when raw fields are needed for debugging.

## Script

Use `scripts/export_piazza_content.py`.

```bash
python agent/skills/skd-piazza-content/scripts/export_piazza_content.py \
  --course-url "https://piazza.com/class/mm0eeh4tgm2x2" \
  --query "final exam" \
  --output-dir output/piazza
```

In a local terminal, run `python -m skd_login.accounts configure piazza` once. Use `--profile NAME` for another alias. With a profile, this script uses the OS vault and does not write a cookie file. For old setups only, credentials can still come from:

- `PIAZZA_EMAIL` / `PIAZZA_PASSWORD`
- or `--credential-path` containing JSON with `email` and `password`

Session cookies default to a file in the system temp directory. Override it
when doing follow-up searches:

```bash
python agent/skills/skd-piazza-content/scripts/export_piazza_content.py \
  --session-state path/to/piazza.session.json \
  --course-url "https://piazza.com/class/..." \
  --query "..."
```

## Output

- `courses.json`: visible courses for the account.
- `posts.txt`: readable text for fetched full posts.
- `announcements.txt`: readable text for announcement posts.
- `matches.txt`: query-matching posts and replies.
- `posts.jsonl`: raw full-post payloads, one JSON object per line.
- `metadata.json`: selected course, query, counts, and output paths.

## Guardrails

- Do not write credentials into docs, tests, committed files, or shell history.
- Do not repeatedly login. Reuse a session state for follow-up searches.
- Keep `--max-posts` bounded; use `--query` before increasing crawl size.
- Treat exported Piazza content as private local output.
- Do not commit exported content, raw post JSON, or session state.
- Use the script read-only; do not create, edit, answer, or delete Piazza posts.

## SOP

For the reusable search and answer-extraction process, read
`references/sop.md`.
