# 服务组件与 `skd-epan` 客户端

先安装可选包：

```powershell
python -m pip install -e ".[accounts]" -e ./packages/skd-login-components -e ./packages/skd-epan
```

## `skd_login_components` 常用模块

以下模块除 `gradescope` 与 `deadlines` 外，一般直接传入已登录的 `SKDLoginClient`。

### 课表与考试（`course`）

```python
from skd_login_components.course import fetch_course_timetable, fetch_course_exams

timetable = fetch_course_timetable(client)
exams = fetch_course_exams(client)
```

教务尚未发布当期考试批次时，`exams` 会正常返回空结果（`exam_batch_id=None`），这不是登录或解析错误。

### 培养方案与修读进度（`curriculum`）

```python
from skd_login_components.curriculum import fetch_training_plan, fetch_plan_completion

plan = fetch_training_plan(client)
completion = fetch_plan_completion(client)
```

`completion` 原样保留 EAMS 的要求层级与完成状态，适合用来解释还缺哪类学分，不要自己重写一套毕业判定逻辑。

### Blackboard（`blackboard`）

```python
from skd_login_components.blackboard import BlackboardClient

bb = BlackboardClient(client)
courses = bb.list_courses()
deadlines = bb.fetch_deadlines()
```

### Gradescope（`gradescope`）

```python
from skd_login_components.gradescope import fetch_gradescope_deadlines

items = fetch_gradescope_deadlines(email, password)
```

### 统一 DDL 与 ICS（`deadlines` / `refresh_deadlines`）

```python
from skd_login_components.deadlines import dedupe_deadlines, render_deadlines_ics

items = dedupe_deadlines([*blackboard_items, *gradescope_items])
ics = render_deadlines_ics(items)
```

### 个人记录、E 云课堂、课程回放、校邮配置与门户

- `skd_login_components.ecourse` / `ecourse_cli`：E 云课堂课程、公告、课件、作业、小测开放状态与提交记录。新增方法与辅助函数：
  - `EcourseClient.enrollments(course_id, *, role=None)`：调用 `GET /api/course/{course_id}/enrollments`，按角色筛选同学、助教或教师名单及邮箱。
  - `EcourseClient.watch_snapshot(...)`：在 `scan()` 结果上可选并入课程公告，产出用于比对的状态快照。
  - `summarize_watch_changes(previous, current, *, kinds=None)`：对比前后两次快照，汇总新发布/新开放小测、新作业和新公告。
- `skd_login_components.replay`（`ElrcReplayClient`）：只读访问上海科技大学云录播（ELRC），复用 `SKDLoginClient` 完成 CAS SSO。
  - 常用方法：`authenticate()`、`list_courses(query=..., semester=...)`、`list_sessions(course_id, record_id, ...)`、`get_video_detail(video_id)`、`fetch_builtin_transcript(video_id)`、`ffmpeg_headers(stream_url)`、`download_clip(stream_url, output_path, start=..., end=..., audio_only=False)`。
  - 辅助函数：`select_session(...)`（按最新/星期几/日期/周次选节次）、`choose_video(...)`（按机位或 `video_id` 选流）、`build_ffmpeg_clip_command(...)`（`-ss` 前置走 HTTP Range）、`transcribe_audio(...)`（支持 `auto` / `none` / `faster-whisper` / `whisper` / `openai-api`）。
- `skd_login.coremail_provision`：辅助用户在可见浏览器里登录上科大校邮并生成 16 位 IMAP 客户端专用密码（遇到短信二次验证或验证码必须由本人手动完成）。
  - 主要函数：`provision_coremail_imap_password(...)`、`save_provisioned_imap_credentials(...)`（将 IMAP 专用密码存入 `campus-mail`，若原网页密码与之不同则备份到 `campus-mail-web`）、`verify_imap_login(...)`、`extract_client_password_from_text(...)`。
- `skd_login_components.personal_records`：学期成绩、GPA、评教待办与官方成绩单办理入口。
- `skd_login_components.portal`：`egate-new` 服务目录与官方跳转链接（`fetch_portal_service_catalog`）。
- `skd_login_components.student_profile`：学生信息（`fetch_student_profile`）。
- `skd_login_components.holiday_registration`：假期离返校登记（`fetch_open_holidays`；提交属写操作，必须先经用户确认）。
- `skd_login_components.legacy_egate`：旧版 eGate/xsfw 辅助函数。

## `skd_epan.EpanClient`

`EpanClient` 复用 `skd-login` 的 IDS 档案（或显式 `--credential-path` / 环境变量）完成 CAS → EPAN SSO。

```python
from skd_epan import EpanClient

client = EpanClient()  # 默认 no_proxy=True，会话存 ~/.skd-epan/session.json
info = client.login()
entries = client.list_dir("/", space="self")
hits = client.search("slides", mode="fulltext", space="self", limit=20)
```

常用方法：

- 认证与查看：`login(force_sso=False)`、`list_dir(path, space=...)`、`walk(path, space=...)`、`stat(path, space=...)`、`search(query, mode=..., space=...)`、`revisions(path, space=...)`、`read_bytes(path, space=...)`
- 传输与同步：`download_file(...)`、`download_dir(...)`、`upload_file(...)`、`upload_dir(...)`、`plan_sync(...)`、`execute_sync(...)`
- 写操作（先经用户确认）：`mkdir(...)`、`move(...)`、`copy(...)`、`delete(...)`、`restore_revision(...)`

日常命令行和挂盘场景直接看 [EPAN 实用手册](epan-guide.md)。

## 来自 Better SKD 的工作流边界

仓库只借用了 Better SKD 里轻量、可直接落地的两块规则，不引入它的后端服务：

- `skd-deadlines` 复用本仓库的 `DeadlineItem` 与 ICS 渲染，把 E 云课堂、Blackboard、Gradescope、Hydro 与选定的本地 NextDDL 快照合并（旧快照里由状态反推的提交布尔值不可直接当真）。
- `skd-course-hub` 参考课程号规范化规则，把 CourseBench 与 iTechX 的公开查询结果挂到课程快照上。
- `skd-genai` 使用 GenAI 官方网页对话，与 Better SKD 的代理、计费和图片服务无关。
- 校园地图、论坛、教师库、消息推送、知识库同步、GenAI 代理、代评教与自动选课都不在本仓库范围内。
