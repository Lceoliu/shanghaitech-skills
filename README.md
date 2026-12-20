# 上科大 Skills（`shanghaitech-skills`）

把上海科技大学常见的校园平台、课程回放、GenAI 对话、EPAN 网盘挂载和校邮收发收进同一个仓库，既提供 Python/CLI 工具，也提供给 AI Agent 用的 21 个 Skills。

[安装 Skills](agent/README.md#安装) · [配置账号](agent/docs/install.md#首次配置账号) · [EPAN 手册](agent/docs/epan-guide.md) · [平台清单](agent/skills/skd-campus/references/platforms.json) · [架构说明](agent/docs/architecture.md)

## 快速上手（日常只要配两套账密）

在仓库根目录执行：

```powershell
# 1. 安装运行依赖（核心登录 + 系统凭据库 + 校园服务组件 + EPAN 网盘）
python -m pip install -e ".[accounts]" -e ./packages/skd-login-components -e ./packages/skd-epan

# 2. 交互式配置账号（密码直接进系统凭据管理器，不存明文文件）
python -m skd_login.accounts setup

# 3. 查看已配置状态（不会打印密码）
python -m skd_login.accounts status
```

日常只需要提供两套账密：

- **IDS 学号 + 密码**（`ids/default`）：EAMS 教务、Blackboard、E 云课堂、课程回放（ELRC）、EPAN 网盘、GenAI、eGate、OA 全都复用这一套。
- **校邮账号 + 密码**（`campus-mail/default`）：只有校邮的网页/IMAP 密码跟 IDS 不一样。如果先填了网页登录密码，可以再跑 `python agent/skills/skd-campus-mail/scripts/campus_mail.py setup-imap`，脚本会自动打开网页辅助生成并保存 IMAP 专用密码（原网页密码会备份到 `campus-mail-web`，遇到短信二次验证或验证码时仅需你在浏览器里手动完成）。如果本机已有 `edge-email`，直接绑定即可，不用再配 IMAP 密码。

其他平台不用操心：

- **CourseBench、iTechX** 是公开站，免登录直接查。
- **Piazza、Gradescope、Hydro OJ、OpenSIST** 是校外或独立课程站，**平时不用完全不需要配**；哪门课用到了，再按[首次配置账号](agent/docs/install.md#首次配置账号)单独配，或者直接走浏览器。

### 把 Skills 装进 Agent

任选一种方式：

```powershell
# 方式一：用 Skills CLI 安装（需要 Node.js / npm）
npx --yes skills add ./agent/skills --agent codex --skill "*" --yes

# 方式二：用仓库自带脚本安装（支持 codex / claude / cursor / antigravity）
python agent/scripts/install_skills.py --target codex
```

装好后可以直接问 Agent「查一下 EAMS 这学期课表」「这两周还有什么作业没交」「找一下上节周三的课程回放并整理文字稿」「去 EPAN 共享空间找讲义」。

### 用上科大 GenAI 跑本机 Agent

已有 IDS 档案和 Chrome 时，在仓库根目录运行：

```powershell
python -m pip install -e ".[accounts,genai]"
python agent/skills/skd-genai/scripts/openai_api.py --codex

# 其他使用 OpenAI SDK 的 Agent 则运行：
python agent/skills/skd-genai/scripts/openai_api.py --run python my_agent.py
```

两种启动方式选一种。`--codex` 使用已安装的 Codex CLI，只对本次进程指定本机 Responses 服务，不改全局配置。`--run` 后面跟你的 Agent 启动命令。默认只开放 `DeepSeek-V4.1-Flash`。支持[增量输出、工具往返、文档上传与 OpenAI SDK](agent/docs/api-contracts.md#genai)。

Agent 的指令、对话、工具描述和工具返回内容也会进入学校网页会话。只在允许把相关内容发给所选模型的目录里使用。工具执行与审批仍由 Agent 负责。

## 完整功能总表

仓库目前收录 **15 个平台 + 4 个通用入口 + 2 个底层开发 Skill = 21 个 Skills**，按 6 大类整理如下：

### 1. 总入口与跨平台汇总

| 功能 | Skill | 能做什么 |
| --- | --- | --- |
| 校园路由 | [`skd-campus`](agent/skills/skd-campus/SKILL.md) | 只记得平台简称或网址时，按 `platforms.json` 识别平台和鉴权方式，转给对应 Skill |
| 跨平台 DDL 与 ICS 导出 | [`skd-deadlines`](agent/skills/skd-deadlines/SKILL.md) | 合并刷新 E 云课堂、Blackboard、Gradescope、Hydro 与本地 NextDDL 快照，导出 ICS 日历文件；缺日期的作业单独列出 |
| 单课全景查询 | [`skd-course-hub`](agent/skills/skd-course-hub/SKILL.md) | 按课号把培养方案归属、课表、考试和 Blackboard、CourseBench、iTechX 资料串到一起（可配合 iTechX 一起查期末考试时间与往年试卷） |

### 2. 教务与学业档案（EAMS）

| 功能 | Skill | 能做什么 |
| --- | --- | --- |
| 课表、考试、培养方案、成绩与评教 | [`skd-academic-overview`](agent/skills/skd-academic-overview/SKILL.md) | 查课表与考试安排、培养方案与修读进度、学期成绩与 GPA、评教待办，以及官方中英文成绩单（电子证明中心）办理指引 |

### 3. 课程教学、回放、作业与讨论

| 功能 | Skill | 能做什么 | 使用说明 |
| --- | --- | --- | --- |
| E 云课堂全流程 | [`skd-ecourse`](agent/skills/skd-ecourse/SKILL.md) | 查公告、课件、作业截止时间、小测开放状态和提交记录，查同学/助教/教师名单与邮箱（`members`），下载附件，配合状态文件对比和定时监测变化（`watch`） | `watch` 只做监测提醒，不无人确认自动交测验；上传、存草稿和正式提交需单独确认 |
| 课程回放（ELRC） | [`skd-replay`](agent/skills/skd-replay/SKILL.md) | 按最新一节、星期几或日期查云录播课程回放链接，按时间区间下载视频或紧凑音频；优先查网站内置转写和摘要，缺失时可选本地 Whisper 或 OpenAI 兼容 ASR 转写 | 只读访问，复用 IDS 登录；音视频截取需要 `ffmpeg`，ASR 按需选装 |
| Blackboard 内容与附件 | [`skd-blackboard-content`](agent/skills/skd-blackboard-content/SKILL.md) | 搜课程内容、作业说明和 DDL，导出正文，下载指定章节附件 | 复用了 IDS 登录 |
| 统一作业提交与回执核对 | [`skd-assignment-submit`](agent/skills/skd-assignment-submit/SKILL.md) | 处理 Blackboard 附件、Gradescope PDF 题页映射/代码、Hydro 源码提交 | 先核对目标与文件，确认后提交并查新回执；E 云课堂走它自己的提交流程 |
| Piazza（按需选配） | [`skd-piazza-content`](agent/skills/skd-piazza-content/SKILL.md) | 搜公告、帖子和师生回复，导出讨论文本 | 独立账号，只读不发帖 |
| Gradescope（按需选配） | [`skd-gradescope`](agent/skills/skd-gradescope/SKILL.md) | 查课程、作业、截止时间和列表提交状态 | 独立账号；列表不含完整批改反馈 |
| Hydro OJ（按需选配） | [`skd-hydro`](agent/skills/skd-hydro/SKILL.md) | 查作业常规/最终截止时间、训练题单和进度 | 按课程单独配 HTTPS 实例与账号 |

### 4. EPAN 校园网盘与本地挂盘

| 功能 | Skill | 能做什么 |
| --- | --- | --- |
| EPAN 网盘 CLI 与 Windows 挂盘 | [`skd-epan`](agent/skills/skd-epan/SKILL.md) | 切换多空间（`self`/`ent`/`share_in`/`share_out`/`all`），`search` 全文/路径搜索、`tree` 目录树、递归下载上传、单向 `sync --dry-run`、30 天历史版本 `revisions`/`restore`，以及 Windows 一键挂盘（WebClient / `WinFsp + rclone`）与 `doctor` 体检 |

详细用法和排障见 [EPAN 实用手册](agent/docs/epan-guide.md)。

### 5. 校园办事、校邮、通讯录与 GenAI

| 功能 | Skill | 能做什么 | 使用说明 |
| --- | --- | --- | --- |
| GenAI 对话与 Agent | [`skd-genai`](agent/skills/skd-genai/SKILL.md) | 查模型、连续追问、上传文档、流式调用 Chat Completions 和 Responses，接入 Codex CLI | 复用 IDS，另装 GenAI 依赖；部分模型会扣额度或将数据送出校外 |
| 上科大校邮 | [`skd-campus-mail`](agent/skills/skd-campus-mail/SKILL.md) | 搜邮件、看正文/收件人/附件列表；支持 `setup-imap` 填网页密码后自动辅助生成并保存 IMAP 专用密码（仅短信二次验证需本人操作）；绑定 `edge-email` 后可下载附件、起草、回复、回复全部、转发、发信、打标签和移动 | 没绑 `edge-email` 时走官方只读 IMAP |
| eGate 服务大厅与活动 | [`skd-egate`](agent/skills/skd-egate/SKILL.md) | 查服务目录与官方入口、形策本学期与累计次数、已参加活动；提供请假/办件进度与图书馆讨论室预约网页指引 | 请假审批和讨论室预约走登录后网页，不代办 |
| OA 通讯录 | [`skd-oa`](agent/skills/skd-oa/SKILL.md) | 按姓名和部门查办公联系方式 | 走浏览器会话或指定的授权 CSV，不含审批 |

### 6. 公开课程资料与升学信息

| 功能 | Skill | 能做什么 | 使用说明 |
| --- | --- | --- | --- |
| CourseBench 课程评价 | [`skd-coursebench`](agent/skills/skd-coursebench/SKILL.md) | 按课号或课名查课程、教师、评分和评价 | 免登录公开数据 |
| iTechX 往期课件与往年试卷 | [`skd-itechx`](agent/skills/skd-itechx/SKILL.md) | 查往期课件、讲义、复习资料；加 `--include-exams --all-semesters` 可跨学期查往年试卷（仍排除答案文件） | 免登录公开资料 |
| OpenSIST 留学快照 | [`skd-opensist`](agent/skills/skd-opensist/SKILL.md) | 查留学项目和满足样本量要求的匿名统计 | 读取用户指定的本地快照，未接入实时站内检索 |

> 另有 **2 个底层开发 Skill**，供写脚本或扩平台时参考：[`skd-login-core`](agent/skills/skd-login-core/SKILL.md)（登录与会话管理）和 [`skd-login-components`](agent/skills/skd-login-components/SKILL.md)（校园服务组件）。
>
> 仓库里还有一些无独立平台入口的底层模块：`student_profile.py`（学生信息）、`holiday_registration.py`（假期离返校登记）和 `legacy_egate.py`（旧版 eGate）。

## 仓库外的旧项目边界

| 项目 | 已经收进本仓库的 | 仍在原项目独立运行的 |
| --- | --- | --- |
| `skd_login` / E 云课堂 | CAS 登录、会话复用、课程扫描、成员名单查询、只读变更监测（`watch`）、附件、作业与练习提交 | 定时巡检调度器、按实验归档、照片转 PDF 等个人脚本 |
| `edge-email` | 校邮 Skill 对已有 `edge-email` 服务的调用封装，以及官方 IMAP 专用密码辅助生成（`setup-imap`） | 后台 IMAP 同步、SQLite 归档、SMTP、REST/MCP 服务和网页界面 |
| `course_auto_select` | **未接入**（本仓库只能查课表和评课，不能选课） | 自动选课工作台、浏览器扩展和 Manager/Worker 调度 |
| Better SKD / NextDDL | 课程号关联、跨平台 DDL 汇总、快照导入和 ICS 导出 | 校园地图、论坛、教师库、个人计划、消息推送、文件/知识库同步等 |

## 文档导航

- [Agent Pack 入口与安装](agent/README.md)
- [安装与首次配置账号](agent/docs/install.md)
- [EPAN 网盘与挂盘实用手册](agent/docs/epan-guide.md)
- [仓库架构与依赖方向](agent/docs/architecture.md)
- [安全与凭据规则](agent/docs/security.md)
- [API 接口约定](agent/docs/api-contracts.md)
- [核心登录模块 `skd-login`](agent/docs/core-login.md)
- [服务组件与 `skd-epan` 客户端](agent/docs/components.md)
- [离线检查与实网冒烟测试](agent/docs/testing.md)
- [`skd-epan` 子包说明](packages/skd-epan/README.md)

## 许可

MIT License（见 [LICENSE](LICENSE)）。
