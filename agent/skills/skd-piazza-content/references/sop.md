# Piazza Content SOP

This SOP is for read-only extraction of Piazza course text for AI agents.

## Inputs

- Piazza credentials supplied through `PIAZZA_EMAIL` / `PIAZZA_PASSWORD` or a
  local credential JSON file.
- One of:
  - `course_url`: for example `https://piazza.com/class/<network_id>`.
  - `course_id`: the network id from the class URL.
  - `course_query`: a course name, number, or term fragment.
- Optional `query`: the user's topic, such as `final exam`.
- Optional `session_state`: cookie cache path.

## Standard Flow

1. Establish one session:

```bash
python agent/skills/skd-piazza-content/scripts/export_piazza_content.py \
  --list-courses \
  --output-dir output/piazza
```

2. Export the target course with a topic query:

```bash
python agent/skills/skd-piazza-content/scripts/export_piazza_content.py \
  --course-url "https://piazza.com/class/<network_id>" \
  --query "final exam" \
  --output-dir output/piazza
```

3. Read files in this order:

- `matches.txt`: first-pass evidence for the user's question.
- `announcements.txt`: official instructor or TA announcements.
- `posts.txt`: full fetched posts, including answers and follow-ups.
- `posts.jsonl`: raw API payload if the text renderer missed a field.

4. Answer with concise citations to post ids or subjects. Do not paste long
course-material blocks unless the user explicitly asks.

## Matching Guidance

- For exams, search variants such as `final exam`, `final`, `exam`,
  `cheatsheet`, `cheat sheet`, `policy`, `open book`, and `closed book`.
- Prefer instructor/TA answers and announcement posts over student guesses.
- If a post contains conflicting comments, state the conflict and identify the
  latest instructor/TA answer.
- If `matches.txt` is empty, rerun with a broader query and slightly larger
  `--max-posts`.

## Operational Limits

- Use one login session per run.
- Reuse session state for follow-up searches.
- Keep `--max-posts` bounded; do not scrape the entire class unless needed.
- Do not commit `output/piazza`, `*.session.json`, or credential files.
- Do not use mutating Piazza API methods in this skill.
