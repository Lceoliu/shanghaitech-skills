# 上科大 Skills

[安装](agent/README.md#安装) · [配置账号](agent/docs/install.md#首次配置账号) · [平台清单](agent/skills/skd-campus/references/platforms.json) · [开发文档](agent/docs/architecture.md)

在仓库根目录安装到当前项目：

```sh
npx --yes skills add ./agent/skills --agent codex --skill "*" --yes
```

要用 Python 脚本，再按[安装说明](agent/docs/install.md#skills)准备依赖。学校统一认证可以跨课程平台复用；Piazza、Gradescope、校邮和 Hydro 各用自己的账号或本地配置。

## 按任务找入口

| 你想做什么 | 用哪个 Skill |
| --- | --- |
| 只记得平台简称或网址 | [校园入口](agent/skills/skd-campus/SKILL.md) 识别平台和操作，转给对应 Skill。 |
| 这两周还有什么没交？ | [作业总览](agent/skills/skd-deadlines/SKILL.md) 刷新 E 云课堂、Blackboard、Gradescope 和 Hydro，也能合并 NextDDL 快照、导出 ICS。缺日期的作业单列。 |
| 这门课算哪类学分，什么时候上课、考试？ | [单课查询](agent/skills/skd-course-hub/SKILL.md) 按课号关联培养方案、课表和考试，可补充 Blackboard、CourseBench 和 iTechX 资料。 |
| 把文件交上去，确认学校收到了 | [作业提交](agent/skills/skd-assignment-submit/SKILL.md) 处理 Blackboard 附件、Gradescope PDF 题页映射或代码、Hydro 源码。先核对目标和文件，确认后提交，再查新回执。E 云课堂走自己的提交流程。 |

### 12 个平台

| 平台 | 已有功能 | 使用条件或范围 |
| --- | --- | --- |
| [E 云课堂](agent/skills/skd-ecourse/SKILL.md) | 查公告、课件、作业、小测开放状态和个人记录，下载附件，比较两次扫描的变化。 | 上传、存草稿、交作业和练习有单独的确认步骤。见[学生端功能目录](agent/skills/skd-ecourse/references/capabilities.md)。 |
| [Blackboard](agent/skills/skd-blackboard-content/SKILL.md) | 搜课程内容、作业说明和截止时间，导出正文，下载指定章节的附件。 | 交附件走官网，查到截止时间不代表已交。 |
| [Piazza](agent/skills/skd-piazza-content/SKILL.md) | 搜公告、帖子和师生回复，导出讨论文本。 | 只读，不发帖。 |
| [Gradescope](agent/skills/skd-gradescope/SKILL.md) | 查课程、作业、截止时间和列表里的个人提交状态。 | 提交走官网；列表状态不包含完整批改反馈。 |
| [Hydro OJ](agent/skills/skd-hydro/SKILL.md) | 查作业的常规和最终截止时间、训练题单及进度。 | 按课程配置站点；提交走网页或兼容的 HTTPS 实例。新评测记录不等于判题通过。 |
| [EAMS 教务](agent/skills/skd-academic-overview/SKILL.md) | 查课表、考试、培养方案完成度、成绩、学期 GPA 和评教待办。 | 正式中英文成绩单走电子证明中心。选课另见下文。 |
| [eGate](agent/skills/skd-egate/SKILL.md) | 查办事入口、形策本学期和累计次数、已参加活动。 | 请假、办件进度、讨论室空位和本人预约走登录后的网页，未接入代办或预约。 |
| [校邮](agent/skills/skd-campus-mail/SKILL.md) | 查邮件、正文、收件人和附件；可起草、回复全部、转发、发送、打标签和移动。 | 直连 IMAP 只读近期收件箱；下载附件和写入依赖 `edge-email`。 |
| [OA](agent/skills/skd-oa/SKILL.md) | 按姓名和部门查办公联系方式。 | 登录后的通讯录或指定的授权 CSV，不含审批。 |
| [CourseBench](agent/skills/skd-coursebench/SKILL.md) | 按课号或课名查课程、教师、评分和评价。 | 公开数据，不是教务选课记录。 |
| [iTechX](agent/skills/skd-itechx/SKILL.md) | 查往期课件、讲义和复习资料链接。 | 公开课程资料。 |
| [OpenSIST](agent/skills/skd-opensist/SKILL.md) | 查留学项目和满足样本量要求的匿名记录数。 | 读取用户指定的本地快照，未接入站内实时检索。 |

另有两个开发用 Skill：[登录与会话](agent/skills/skd-login-core/SKILL.md)和[校园服务组件](agent/skills/skd-login-components/SKILL.md)。连同上面的 4 个通用入口和 12 个平台，共 18 个。

## 旧项目里还有什么

| 来源 | 已经接到这里 | 仍在原项目或外部运行 |
| --- | --- | --- |
| `skd_login` / E 云课堂 | 登录、会话复用、课程扫描、附件、作业与练习、提交记录。 | 以前的定时检查、按实验归档、照片合成 PDF 和复习资料整理是单独任务。安装 Skills 不会启用后台轮询。 |
| Edge Email Helper | 校邮 Skill 能连接已有的 `edge-email` 服务。 | IMAP 全量及增量同步、SQLite 归档、SMTP、REST/MCP、网页检查台、AI 摘要和回复草稿在邮件助手。每日提醒另行调度。 |
| `course_auto_select` | **尚未接入**。本仓库能查课表和课程评价，不能选课。 | 网页工作台查课程、看课表冲突、管理安排；扩展支持筛选、收藏、暂存和单次选课。Manager/Worker 管理多账号、定时安排、优先级和结果，选中后联动停止同课其他班次。退课走教务原页面。 |
| Better SKD / NextDDL | 复用课程关联、作业汇总、快照导入和日历导出。 | 个人计划、推送、校园地图、论坛、教师库、知识库与搜索、网盘分享链接解析、GenAI 代理仍属原应用。评教和形策在这里仅做查询。 |

原来的 E 云课堂项目有真实提交和读回记录。统一仓库里的 Blackboard、Gradescope、Hydro 提交与回执通过了模拟测试，尚未逐站实交验收。导出 ICS 是生成文件，不会创建日历订阅。

还有一些底层能力没有独立的平台入口：[学生信息](packages/skd-login-components/src/skd_login_components/student_profile.py)、[假期离返校登记](packages/skd-login-components/src/skd_login_components/holiday_registration.py)和[旧版 eGate](packages/skd-login-components/src/skd_login_components/legacy_egate.py)。这些组件不另算平台。

## Python 开发：skd-login

ShanghaiTech CAS / EAMS login core for Python applications and agents.

The default package handles login, session persistence, credential profiles,
captcha hooks and thread-safe access. It also includes the Edge Email Helper
client. Academic service adapters live in `skd-login-components`.

### Install

From a clone or source archive, run these commands from the repository root:

```bash
python -m pip install -e ".[accounts]" -e ./packages/skd-login-components
```

For the Skills themselves, follow the [one-line Agent installation](agent/README.md#安装).
For development, add `dev` to the core extras. The core-only install is `python -m pip install -e .`.

### Core Usage

```python
from skd_login.core import SKDLoginClient

client = SKDLoginClient(
    credential_path="./user.secret",
    session_state_path="./skd_session.json",
)

client.restore_or_login()
print(client.get_student_info())
client.save_session_state()
client.close()
```

The top-level package also exports the same core symbols:

```python
from skd_login import SKDLoginClient, ThreadSafeClient
```

### Optional Components

Install `skd-login-components` before importing campus service modules:

```python
from skd_login.core import SKDLoginClient
from skd_login_components.course import fetch_course_timetable
from skd_login_components.blackboard import BlackboardClient

client = SKDLoginClient(credential_path="./user.secret")
client.restore_or_login()

timetable = fetch_course_timetable(client)
blackboard = BlackboardClient(client)
courses = blackboard.list_courses()
```

Component package boundaries:

| Package | Scope |
|---|---|
| `skd_login` | CAS/EAMS login, local account profiles, Edge Email Helper client |
| `skd_login_components.course` | EAMS timetable, exams, catalog, ICS |
| `skd_login_components.curriculum` | Training plan and completion status |
| `skd_login_components.personal_records` | Term grades, GPA, evaluation tasks and transcript workflow |
| `skd_login_components.ecourse` | Course content, attachments, assignments, quizzes and submission records |
| `skd_login_components.blackboard` | Blackboard courses, resources, files, DDL |
| `skd_login_components.gradescope` | Gradescope courses, assignments, DDL |
| `skd_login_components.deadlines` | Unified deadline dataclass, filters, ICS |
| `skd_login_components.refresh_deadlines` | Live refresh from configured sources |
| `skd_login_components.portal` | egate-new service catalog and launch URLs |
| `skd_login_components.student_profile` | Full student profile via jbxxapp |
| `skd_login_components.holiday_registration` | Holiday leave registration |
| `skd_login_components.legacy_egate` | Legacy egate/xsfw helpers |

Agent-facing docs and installable skills live under `agent/`.

### Credentials

For Skills, [configure a local account once](agent/docs/install.md#首次配置账号) to use the OS credential store. The options below remain available for existing programmatic clients.

Credentials are resolved in this order:

1. Explicit `username` / `password`
2. `credential_path`
3. `SKD_USERNAME` / `SKD_PASSWORD`

Supported credential file formats:

```ini
[user_info]
username = your_id
password = your_password
```

```json
{"username": "your_id", "password": "your_password"}
```

```text
your_id
your_password
```

Never commit credential or session-state files.

### Captcha

Captcha solving is optional and pluggable:

```python
from skd_login.core import SKDLoginClient, default_ddddocr_solver

client = SKDLoginClient(
    credential_path="./user.secret",
    captcha_solver=default_ddddocr_solver(),
)
client.login()
```

### Testing

No test command below uses real credentials unless the `integration` marker is
explicitly selected and `SKD_USERNAME` / `SKD_PASSWORD` are set.

```bash
# Login core only
pytest -q -m "not integration and not extras"

# Core + component mocked tests
pytest -q -m "not integration"

# Real network/account tests
SKD_USERNAME=xxx SKD_PASSWORD=xxx pytest -q -m integration
```

## License

MIT
