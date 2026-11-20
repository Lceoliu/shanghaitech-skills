---
name: skd-opensist
description: 查询用户明确指定的上海科技大学 OpenSIST 留学申请快照：按学校或项目名查项目，并查看符合最低样本量的项目记录数。Search a user-provided OpenSIST snapshot for graduate programs and privacy-limited record counts; guide independent account sign-in on the official site. 不实时抓取，不输出申请人资料或逐条申请结果。
---

# OpenSIST 留学项目查询

用本技能目录下的 `scripts/opensist.py`（Python 3.10+，无需依赖）。只处理用户指定、已有权访问的 `opensist_dataset.json`；不要在用户目录搜索其他快照，不要读取或回传 `raw/`、申请人背景、逐条申请结果、项目原始 Markdown 或其他自由文本。没有快照时，引导用户直接在官方网站查询，不代为登录、获取会话或下载数据。

```text
python -X utf8 "<skill-dir>/scripts/opensist.py" --snapshot "<opensist_dataset.json>" search "学校或项目名"
python -X utf8 "<skill-dir>/scripts/opensist.py" --snapshot "<opensist_dataset.json>" show <PROGRAM_ID>
python -X utf8 "<skill-dir>/scripts/opensist.py" --snapshot "<opensist_dataset.json>" summary <PROGRAM_ID>
```

- 用 `search` 匹配快照中的学校、项目、学位、地区或内部项目 ID；有多个合理匹配时请用户选择，不混合项目。默认最多显示 10 条，可用 `--limit`（1–20）。`show` 只返回目录字段，不把快照当学校官方资料。
- 仅在用户明确问样本量时用 `summary`。一个项目至少有 5 位不同申请者才显示全快照的申请**记录数**；这不是申请人数。无数据或未达到门槛都不返回数字；缺申请表或身份关联字段无法判断时标为不可用。不按年份、结果或个人背景切分，不估算个人录取概率。
- 答复标注快照内的 `snapshot_date`、`timezone` 和来源；不用文件修改时间或当前时间代替。快照里的项目目录和社区自报记录可能不完整；材料、费用、截止日期以学校官网为准。
- 退出码 `0` 表示读取成功（搜索可无匹配，计数也可能不公开）；`3` 表示指定项目 ID 不在快照内；`1` 表示快照无法读取或格式不支持；`2` 表示命令行参数错误。

## 官网查询与登录

在用户平时使用的浏览器打开 [OpenSIST 官网](https://opensist.tech/)，用户可在同一浏览器已登录的会话中直接查询。未登录时，站点跳转到「用户登录」，由用户本人用上科大邮箱及 OpenSIST **独立密码**进入（不是 IDS）。首次使用点击「注册账号」，忘记密码点击「忘记密码？」；会话过期或需要换号时由用户本人在站内重新登录。不要要求用户在聊天、命令行或日志里提供密码、Cookie 或令牌。首版不代操作站内会话或查询；用户没有授权站内访问、也未指定可读快照时，停止查询。
