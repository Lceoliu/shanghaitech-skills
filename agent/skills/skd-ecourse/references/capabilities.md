# 学生端功能目录与覆盖

依据：[学校 E云课堂服务说明](https://it.shanghaitech.edu.cn/Eykt/list.htm)、
[官方学生手册](https://it.shanghaitech.edu.cn/_upload/article/files/bd/2f/99c313bc47f5957bbd86aebd307f/8d56d144-969b-495f-bbe9-a875d3a60980.pdf)
及 2026-10-09 当前账号页面/前端代码。只覆盖学生角色，不声称教师或管理员全量功能。

状态：**R** 已实现且真实只读验证；**M** 已实现、静态契约+模拟测试，未真实写入；
**I** 已整理入口/功能，专门 API 未实现或未验证（不能说“已支持全部自动化”）。

| 功能 | 状态 | 可用入口/边界 |
|---|---|---|
| CAS、ecourse 会话恢复 | R | login；不改认证核心，不传 Origin:null |
| 全部课程、课程筛选 | R | courses；按真实 query/semester 筛选 |
| 课程目录、单元、章与活动 | R | course、modules、activities |
| 公告/通知正文 | R | course 的 bulletins；不自动标记已读 |
| 课件/课件附件、作业正文 | R | activity；保留 data.description 和 uploads |
| 附件下载 | R | download；尊重 allow_download；真实下载并校验一个 17,159 字节附件 |
| 全课程作业、截止日期、个人状态 | R | homework、scan；北京时间、未知日期保留 null |
| 个人提交记录 | R | homework-records；只用当前 uid |
| 分组提交记录 | M | homework-records --group-id；未真实验收 |
| 上传作业附件 | M | upload --confirm；存储分支分开处理 |
| 作业草稿/新提交/更新草稿 | M | prepare-homework → submit --confirm；is_draft / POST / PUT |
| 练习/小测列表、开放与次数 | R | quizzes、quiz、scan；没有 distribute 请求 |
| 个人测验记录、已有暂存 | R | quiz；404 表示无暂存，不触发新 attempt |
| 开始练习、取当前试卷 | M | begin-quiz --confirm-start；有副作用，未真实开始 |
| 题型答案编码、离线答案预览 | M | prepare-quiz；AI 推理在 skill 工作流里，无内置外部 LLM 密钥 |
| 最终测验提交 | M | submit --confirm；一次提交后读回记录 |
| 待办、增量状态变化 | R/M | scan 查询真实验证；前后快照对比模拟测试 |
| 首页动态、最近访问 | I | 手册入口；不伪造访问/学习轨迹 |
| 个人笔记、笔记本 | I | 手册/页面入口；独立 API 未实现 |
| 个人档案、账户资料与设置 | I | 手册入口；不改账户凭据 |
| 文件/资源中心 | I | 课程附件可读；个人文件中心未实现 |
| 互动教材、个人题库、错题本 | I | 手册入口；不读取隐藏教师题库/答案 |
| 临时加入课程 | I | 手册入口；有写入副作用，未实现 |
| 课程成员与邮箱 | R | `members`（`enrollments()`）；按 `all`/`student`/`instructor`/`instructor_assistant` 筛选，不枚举其他学生提交 |
| 腾讯会议、录播 | I | 活动元信息可见；启动会议/观看未实现 |
| 点名、签到及其记录 | I | 手册入口；不自动签到或伪造出勤 |
| 抢答、随堂测试、教学反馈、问卷 | I | 手册/当前导航入口；不等同于课后 exam |
| 讨论、回复、点赞 | I | 手册入口；尚未实现发布/互动 |
| 成绩、学习分析 | I | 手册入口；专门统计 API 未实现 |
| 课程 AI 学伴、知识图谱 | I | 手册/当前页面入口；无 API 验收 |
| 每日检查与定时开放检查（`watch`） | R | `watch`（`watch_snapshot()` + `summarize_watch_changes()`）；原子写状态文件对比新小测/新开放小测/新作业/新公告；不自动创建调度，不无人确认自动作答/提交计分测验 |

## 实际接口契约

- POST `/api/my-courses`：`page,page_size,fields,conditions`；返回 courses 与分页。
- GET `/api/courses/{id}/{modules|activities|bulletins|exams}`：各自返回同名集合。
- GET `/api/courses/{id}/homework-activities`：homework_activities 与分页。
- GET `/api/course/{id}/enrollments`：返回 `enrollments` 数组（含 `user.name`、`user.user_no`、`user.email` 与 `roles`）。
- GET `/api/activities/{id}`：根活动对象；正文在 data.description。
- GET `/api/activities/{id}/students/{当前uid}/submission_list`：list。
- GET `/api/exams/{id}`：元信息；`/submissions`：个人记录；
  `/submissions/storage`：已有暂存（无记录时 404）。
- **GET `/api/exams/{id}/distribute` 不是只读**；分配试卷并进入答题流程。
- 写入格式与流程见 [submissions.md](submissions.md)。

代码依据来自当前站点自身公开 JS，而非猜测：
`66297.1f18b43d.js:1@110900`（学生作业提交）、
`82578.085b3402.js:1@78159,93052`（测验暂存/分配）、
`15738-2fb62eab.js:1@20682`（题型答案）、
`7676-011ef5ef.js:1@306717` 与 `57266-7a08f0c0.js:1@151`（上传分支）。
构建文件名不是永久 API；平台更新后重新核对契约，不无条件重放历史写请求。
