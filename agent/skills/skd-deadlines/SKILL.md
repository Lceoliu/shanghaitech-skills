---
name: skd-deadlines
description: 实时刷新上科大 E 云课堂、Blackboard、Gradescope、Hydro 的作业总览，或合并本地快照/NextDDL 导出；可生成 ICS。
---

# 上科大作业总览

用本 Skill 的 `scripts/deadlines.py`。用户没有提供快照、说「刷新作业」「查上科大全部 DDL」时，直接跑 `--refresh`。

```text
python deadlines.py --refresh --days 14 --ics assignments.ics
python deadlines.py --refresh ecourse blackboard gradescope
python deadlines.py --refresh hydro --hydro-profile COURSE
python deadlines.py --source ecourse=ecourse.json --source nextddl=export.json
```

`--refresh` 不带站点时读取已配置的来源，未配置逐项标 `skipped`；点名的来源读不到则算失败。E 云课堂与 Blackboard 用既有 IDS，Gradescope/Hydro 用各自本地档案，可设 `--gradescope-profile` 和 `--hydro-profile`。用旧会话时可传 `--session-state FILE`（IDS/EAMS）或 `--ecourse-session FILE`（E 云课堂）。命令只读；Hydro 会在同一次登录下翻页，不假定课程站点 URL。

`--source SOURCE=FILE` 可重复，也能与刷新合用。默认隐藏明确已提交项；`--include-submitted` 保留。缺日期仍单列，未知提交不当成未交，Hydro 保留常规和最终截止。部分来源失败时输出成功部分和来源状态，退出 1，不写 ICS。该命令不创建定时提醒，也不提交作业。
