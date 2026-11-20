---
name: skd-blackboard-content
description: Extract readable text and download attachments from ShanghaiTech Blackboard/eLearning courses using skd-login and skd-login-components. Use when the user asks to download, archive, summarize, or search Blackboard assignments, project descriptions, lecture pages, learning-unit text, slides, PDFs, or other course files.
---

# SKD Blackboard Content

Use this skill to turn Blackboard course content into local text artifacts or
download section-scoped attachments with minimal live login attempts.

## Required Package

Install the component package before using Blackboard APIs:

```bash
pip install skd-login-components
```

For local development in this repo:

```bash
pip install -e packages/skd-login-components
```

## Workflow

1. Reuse an existing session state if possible.
2. Use one authenticated `SKDLoginClient`.
3. Locate the course by `--course-query`.
4. Crawl Blackboard course pages with bounded depth/page limits.
5. Select the best content candidate by `--content-query`.
6. Export text to `content.txt`, with `metadata.json` and `candidates.json`.
7. If the selected content is wrong, inspect `candidates.json` and rerun with a narrower query.

For attachments, select a course homepage section explicitly, keep the default
depth at zero, and increase depth only when the files are inside nested pages.

## Script

Use `scripts/export_blackboard_content.py`.

```bash
python agent/skills/skd-blackboard-content/scripts/export_blackboard_content.py \
  --course-query "Artificial Intelligence" \
  --content-query "Project Assignment 6 Machine Learning" \
  --output-dir output/blackboard
```

Use `scripts/download_blackboard_attachments.py` for files:

```bash
python agent/skills/skd-blackboard-content/scripts/download_blackboard_attachments.py \
  --course-query "BIO1011" \
  --section-query "内容" \
  --extension pdf \
  --output-dir output/blackboard
```

The attachment CLI supports repeated `--extension`, optional `--file-query`,
bounded `--max-depth` / `--max-pages`, and `--dry-run`. It writes
`sections.json`, `manifest.json`, and a `downloads/` directory.

Credentials are read from:

- `SKD_USERNAME` / `SKD_PASSWORD`
- or `--credential-path`

Session cookies default to a file in the system temp directory. To override:

```bash
python agent/skills/skd-blackboard-content/scripts/export_blackboard_content.py \
  --session-state path/to/session.json \
  --course-query "..." \
  --content-query "..."
```

## Guardrails

- Do not write credentials into commands that will be committed, docs, logs, or tests.
- Do not run repeated live logins. Reuse `--session-state`.
- Use `--dry-run` first when unsure which content will match.
- Use a narrow `--section-query`; `--all-sections` must be explicit.
- Attachment downloads default to `--max-depth 0` to avoid leaving the selected
  course section unexpectedly.
- Keep `--max-depth` and `--max-pages` bounded.
- Treat downloaded course material as local/private output.
- Do not commit exported course content or session state.

## SOP

For the generic process and troubleshooting checklist, read
`references/sop.md`.

作业提交和回执由 `skd-assignment-submit` 处理；本查询入口不写入网站。
