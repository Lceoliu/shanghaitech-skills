---
name: skd-course-hub
description: Build a course-centered undergraduate view across ShanghaiTech EAMS, the official training plan and completion status, timetable, exams, and optional Blackboard data. Use when the user asks what a specific course counts toward, whether it is required, when it meets, its exam or deadlines, or where its course materials and discussions live.
---

# SKD Course Hub

Use this skill when the subject is one course rather than the student's entire
academic status. Prefer a course code; ambiguous names must be narrowed before
selecting a course.

## Workflow

1. Reuse one ShanghaiTech session.
2. Run the course-hub export with `--course-query`.
3. Read `summary.txt`, then `course-hub.json` for exact source records.
4. Explain every cultivation-plan occurrence: one course can appear in multiple
   requirement groups, while the official parent group can still deduplicate it.
5. Add `--include-blackboard` only when Blackboard course identity or deadlines
   are needed. This does not crawl course files.
6. For materials or assignment text, invoke `skd-blackboard-content` with the
   resolved course code/name. For posts or TA answers, invoke
   `skd-piazza-content` with the same identity and a bounded query.

## Script

Use `scripts/export_course_hub.py`.

```bash
python agent/skills/skd-course-hub/scripts/export_course_hub.py \
  --credential-path user.secret \
  --session-state session_state.json \
  --course-query CS181 \
  --output-dir output/course-hub
```

## Output

- `course-hub.json`: canonical course identity and matched plan, completion,
  timetable, exam, Blackboard, and deadline records.
- `summary.txt`: compact plan placement and source counts.
- `metadata.json`: query, options, paths, and session provenance.

## Boundaries

- Undergraduate sources only.
- Read-only; it does not enroll, submit, answer, or modify course content.
- Do not broaden into a Blackboard/Piazza crawl without a content query.
- Treat all exports as private local academic data and do not commit them.

## 附上公开课程资料

用 CourseBench 的搜索输出和 iTechX 的查询输出补课程评价入口与公开资料。按课程号严格匹配：
`CS100.01` 可关联 `CS100`，不把 `CS100A` 混进去。社区评价不替代 EAMS 的课程或成绩记录。

```sh
python -X utf8 <本 Skill>/scripts/export_course_hub.py --saved-hub course-hub.json --coursebench-json coursebench.json --itechx-json itechx.json
```

也可把两个公开输出参数加到 `--course-query` 的原流程。已有快照用 `--saved-hub`，不需要登录。

### 组合查法：期末考试时间 + iTechX 往年试卷

用户问某门课“什么时候考试 + 有没有往年试卷/真题”时，可以按两步连查：

1. 先用 `skd-academic-overview`（或本 Skill 导出的 `course-hub.json`）查 EAMS 的 `exams`，确认考试批次、时间、地点和座次。
2. 再用 iTechX 脚本跨学期拉往年试卷（仍会排除答案文件）：

```sh
python -X utf8 agent/skills/skd-itechx/scripts/search_itechx.py <课号> --include-exams --all-semesters
```
