---
name: skd-gradescope
description: Read Gradescope (including 上海科技大学课程) courses, assignments, deadlines, and current user's assignment-list status. Only for the directly bound Gradescope account; not for uploads, grading, feedback exports, or unverified school SSO.
---

# Gradescope 作业查询

用本 Skill 的 `scripts/gradescope.py` 调用 `skd-login-components`。当前使用 Gradescope 独立账号；由用户在本地终端运行 `python -m skd_login.accounts configure gradescope` 一次；后续默认复用该档案，或在子命令前加 `--profile NAME` 选用其他档案。不要用 IDS 凭据替代。如果账号只能经 LMS/SSO 登录，告知该登录方式尚未接入。

```text
python -X utf8 <本 Skill 目录>/scripts/gradescope.py courses
python -X utf8 <本 Skill 目录>/scripts/gradescope.py assignments <从 courses 取的 COURSE_ID>
```

先从本人课程列表选择目标，再查作业；不要猜课程 ID。`due_dates` 是 Unix 秒，显示时转成用户所在时区。`status` 是网站作业列表展示的文本，不自行把无状态或未加载解释成已提交。无上传或评分操作。

作业提交和回执由 `skd-assignment-submit` 处理；本查询入口不写入网站。
