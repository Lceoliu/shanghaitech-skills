# 上科大 Skills 功能详表

[返回首页总表](../../README.md#完整功能总表) · [安装与账号配置](install.md)

仓库目前收录 **16 个平台 + 5 个通用入口 + 2 个底层开发 Skill = 23 个 Skills**，按 6 大类整理如下：

### 1. 总入口与跨平台汇总

| 功能 | Skill | 能做什么 |
| --- | --- | --- |
| 消息中心、知识库与教师查询 | [`skd-campus-center`](../skills/skd-campus-center/SKILL.md) | 汇总校邮、Blackboard、E 云课堂、Piazza、Gradescope，定时检查并推送新增或变化的消息；全文搜索已索引的邮件、课件和回放转写；按姓名、院所或研究方向查六个院所的公开教师目录 |
| 校园路由 | [`skd-campus`](../skills/skd-campus/SKILL.md) | 只记得平台简称或网址时，按 `platforms.json` 识别平台和鉴权方式，转给对应 Skill |
| 跨平台 DDL 与 ICS 导出 | [`skd-deadlines`](../skills/skd-deadlines/SKILL.md) | 合并 E 云课堂、Blackboard、Gradescope、Hydro 的截止时间及本地 NextDDL 快照，导出 ICS 日历文件；缺日期的作业单独列出 |
| 单课全景查询 | [`skd-course-hub`](../skills/skd-course-hub/SKILL.md) | 按课号汇总培养方案归属、课表、考试和 Blackboard 资料，关联 CourseBench 评价与 iTechX 往年试卷 |

### 2. 教务与学业档案（EAMS）

| 功能 | Skill | 能做什么 |
| --- | --- | --- |
| 课表、考试、培养方案、成绩与评教 | [`skd-academic-overview`](../skills/skd-academic-overview/SKILL.md) | 查课表与考试安排、培养方案与修读进度、学期成绩与 GPA、评教待办，以及官方中英文成绩单（电子证明中心）办理指引 |

### 3. 课程教学、回放、作业与讨论

| 功能 | Skill | 能做什么 | 使用说明 |
| --- | --- | --- | --- |
| E 云课堂全流程 | [`skd-ecourse`](../skills/skd-ecourse/SKILL.md) | 查公告、课件、作业截止时间、小测开放状态和提交记录，查同学/助教/教师名单与邮箱（`members`），下载附件，配合状态文件对比和定时监测变化（`watch`） | `watch` 由 Agent 或系统定时调用，首次记录现状，以后只比较变化，不打开或提交测验。上传、存草稿和正式提交需单独确认 |
| 课程回放（ELRC） | [`skd-replay`](../skills/skd-replay/SKILL.md) | 按最新一节、星期几或日期查云录播课程回放链接，按时间区间下载视频或紧凑音频；优先查网站内置转写和摘要，缺失时可选本地 Whisper 或 OpenAI 兼容 ASR 转写 | 只读访问，复用 IDS 登录；音视频截取需要 `ffmpeg`，ASR 按需选装 |
| Blackboard 内容与附件 | [`skd-blackboard-content`](../skills/skd-blackboard-content/SKILL.md) | 搜课程内容、作业说明和 DDL，导出正文，下载指定章节附件 | 复用 IDS 登录 |
| 统一作业提交与回执核对 | [`skd-assignment-submit`](../skills/skd-assignment-submit/SKILL.md) | 处理 Blackboard 附件、Gradescope PDF 题页映射/代码、Hydro 源码提交 | 先核对目标与文件，确认后提交并查新回执；E 云课堂走它自己的提交流程 |
| Piazza（按需选配） | [`skd-piazza-content`](../skills/skd-piazza-content/SKILL.md) | 搜公告、帖子和师生回复，导出讨论文本 | 独立账号，只读不发帖 |
| Gradescope（按需选配） | [`skd-gradescope`](../skills/skd-gradescope/SKILL.md) | 查课程、作业、截止时间和列表提交状态 | 独立账号；列表不含完整批改反馈 |
| SI100B Studio | [`skd-si100b-studio`](../skills/skd-si100b-studio/SKILL.md) | [自定义训练、曲线、断点](../skills/skd-si100b-studio/references/training-contract.md)、CKPT 转 ONNX、对比实验与兼容性测试 | [独立安装与连接](../skills/skd-si100b-studio/references/usage.md)；默认只读，不代交正式评测 |
| Hydro OJ（按需选配） | [`skd-hydro`](../skills/skd-hydro/SKILL.md) | 查作业常规/最终截止时间、训练题单和进度 | 按课程单独配 HTTPS 实例与账号 |

### 4. EPAN 校园网盘与本地挂盘

| 功能 | Skill | 能做什么 |
| --- | --- | --- |
| EPAN 网盘 CLI 与 Windows 挂盘 | [`skd-epan`](../skills/skd-epan/SKILL.md) | 切换多空间（`self`/`ent`/`share_in`/`share_out`/`all`），`search` 全文/路径搜索、`tree` 目录树、递归下载上传、单向 `sync --dry-run`、历史版本查询与恢复 `revisions`/`restore`，以及 Windows 一键挂盘（WebClient / `WinFsp + rclone`）与 `doctor` 体检 |

详细用法和排障见 [EPAN 实用手册](epan-guide.md)。

### 5. 校园办事、校邮、通讯录与 GenAI

| 功能 | Skill | 能做什么 | 使用说明 |
| --- | --- | --- | --- |
| GenAI 对话与 Agent | [`skd-genai`](../skills/skd-genai/SKILL.md) | 查模型、连续追问、上传文档；通过本机 OpenAI 兼容的 Chat Completions 和 Responses 接口流式输出，支持函数和 MCP 工具调用，可接入 Codex CLI | 复用 IDS，需安装 `genai` 依赖；部分模型会扣额度或将数据送出校外 |
| 上科大校邮 | [`skd-campus-mail`](../skills/skd-campus-mail/SKILL.md) | 搜邮件、看正文/收件人/附件列表；支持 `setup-imap` 填网页密码后自动辅助生成并保存 IMAP 专用密码（验证码和短信验证由本人完成）；绑定 `edge-email` 后可下载附件、起草、回复、回复全部、转发、发信、打标签和移动 | 没绑 `edge-email` 时走官方只读 IMAP |
| eGate 服务大厅与活动 | [`skd-egate`](../skills/skd-egate/SKILL.md) | 查服务目录与官方入口、形策本学期与累计次数、已参加活动；查请假、办件进度和讨论室空位 | 确认后可预约讨论室、提交学生请假和假期离返校登记，不代审批 |
| OA 通讯录 | [`skd-oa`](../skills/skd-oa/SKILL.md) | 按姓名和部门查办公联系方式 | 走浏览器会话或指定的授权 CSV，不含审批 |

### 6. 公开课程资料与升学信息

| 功能 | Skill | 能做什么 | 使用说明 |
| --- | --- | --- | --- |
| CourseBench 课程评价 | [`skd-coursebench`](../skills/skd-coursebench/SKILL.md) | 按课号或课名查课程、教师、评分和评价 | 免登录公开数据 |
| iTechX 往期课件与往年试卷 | [`skd-itechx`](../skills/skd-itechx/SKILL.md) | 查往期课件、讲义、复习资料；加 `--include-exams --all-semesters` 可跨学期查往年试卷（仍排除答案文件） | 免登录公开资料 |
| OpenSIST 留学快照 | [`skd-opensist`](../skills/skd-opensist/SKILL.md) | 查留学项目和满足样本量要求的匿名统计 | 读取用户指定的本地快照，未接入实时站内检索 |

> 另有 **2 个底层开发 Skill**，供写脚本或扩平台时参考：[`skd-login-core`](../skills/skd-login-core/SKILL.md)（登录与会话管理）和 [`skd-login-components`](../skills/skd-login-components/SKILL.md)（校园服务组件）。
>
> `student_profile.py`（学生信息）和 `legacy_egate.py`（旧版 eGate）是底层模块。假期离返校登记使用 `holiday_registration.py`，入口见 `skd-egate`。
