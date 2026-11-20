---
name: skd-academic-overview
description: Read ShanghaiTech EAMS training plan, academic progress, timetable, exams, grades and GPA by semester; find course evaluation tasks and the official Chinese or English transcript download.
---

# SKD Academic Overview

Use this skill for undergraduate, student-centered academic questions. Keep the
official EAMS result distinct from suggestions: EAMS decides plan completion;
the agent explains it.

## 学期成绩、正式成绩单和评教

用 `scripts/personal_records.py`，它与下方培养方案脚本分开：

```text
python personal_records.py grades --academic-year 2025-2026 --term 1
python personal_records.py transcript --language en
python personal_records.py transcript --language zh --alumni
python personal_records.py evaluation --only-pending
```

- `grades` 复用 IDS，从 EAMS 的历史成绩页读取课程成绩、学分和学校显示的学期 GPA；不从课程平台或培养计划反推 GPA。已有会话文件可在子命令前用 `--session-state FILE`。
- `transcript` 给出[正式成绩单](https://oaa.shanghaitech.edu.cn/2023/0724/c8996a1079783/page.htm)的「电子证明中心」流程；EAMS 查分结果不能当作盖章成绩单。用户明确要文件时，用已有网页登录进入相应中文/英文成绩单并下载实际 PDF；毕业生走游客入口。
- `evaluation` 只查期中及期末任务和状态。若返回 `browser_required`（退出 3），用已登录的官方网页进入「我的任务」，查看未完成/已完成标签；不点击开始答卷。仅在网页明示无记录时才报无待办。

## Workflow

1. Reuse one `SKDLoginClient` session through `--session-state`.
2. Choose the narrowest view:
   - `plan`: training-plan courses, groups, suggested terms, and substitutions.
   - `progress`: official plan-completion requirements and course results.
   - `overview`: plan, progress, timetable, exams, and optional deadlines.
3. Read `summary.txt` first, then inspect the relevant JSON artifact.
4. For "what is missing", report incomplete official requirement nodes from
   `plan-completion.json`. Suppress failed alternatives beneath an already-passed
   "at least one child" group; do not recompute graduation eligibility from grades.
5. For a day-specific schedule, provide `--week-number` when known. Without it,
   the script filters by weekday but not by the course's active teaching week.

## Script

Use `scripts/export_academic_overview.py`.

```bash
python agent/skills/skd-academic-overview/scripts/export_academic_overview.py \
  --credential-path user.secret \
  --session-state session_state.json \
  --view overview \
  --week-number 3 \
  --output-dir output/academic-overview
```

Add `--include-blackboard-deadlines` only when deadline aggregation is relevant.

## Output

- `training-plan.json`: official plan identity, course groups, courses, terms,
  substitutions, and program text.
- `plan-completion.json`: official hierarchical requirement and course status.
- `timetable.json`, `exams.json`: current EAMS snapshots for `overview`.
  An unpublished current exam batch is represented by an empty exam snapshot.
- `target-date-courses.json`: entries for the selected weekday/week.
- `deadlines.json`: optional Blackboard deadline data.
- `summary.txt`, `metadata.json`: readable result and provenance.

## Boundaries

- Undergraduate EAMS only.
- All operations are read-only.
- Treat output as private local academic data and do not commit it.
- Reuse the session; do not repeatedly log in.
- Do not treat the page's pre-audit result as a final graduation audit.
