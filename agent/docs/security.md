# 安全与凭据规则

## 凭据管理

- 不要把密码、Cookie、令牌、`session.json` 或凭据文件写进源码、文档、日志、截图、测试夹具或 Git 提交。
- 推荐通过 [首次配置账号](install.md#首次配置账号) 的 `python -m skd_login.accounts setup` 配置本地账号：
  - 元数据 JSON 只存用户名和站点地址，密码进操作系统凭据库（Windows 凭据管理器 / macOS 钥匙串 / Linux Secret Service）。
  - 如果系统凭据库不可用或处于锁定状态，程序会直接报错退出，**不会**退回明文文件存储。
  - 兼容历史环境变量或显式 `--credential-path`；当已配置本地档案时，档案优先级高于旧的 `SKD_USERNAME` / `SKD_PASSWORD` 环境变量。
- 用真实账号做调试或冒烟测试时，除非用户明确允许，否则最多做一次实网登录验证。

## 两套核心账号 vs 校外独立账号

- **两套校内核心账号**：
  - `ids`（统一身份认证）：仅用于明确支持校内 IDS 登录的服务（EAMS、Blackboard、E 云课堂、EPAN 网盘、eGate、OA）。
  - `campus-mail`（上科大校邮）：独立客户端专用密码（或绑定本机 `edge-email`）。
- **校外/独立课程账号**：
  - Piazza、Gradescope、Hydro OJ 各自使用独立的本地配置，Hydro 还会把 `--profile` 绑定到指定的 HTTPS 实例地址。
  - **绝对不要拿 IDS 或校邮密码去尝试登录校外站点或独立课程站。**
- **公开与快照来源**：
  - CourseBench 和 iTechX 只访问公开页面，不带任何登录态或 Cookie。
  - OpenSIST 本地查询读取用户选定的快照，不代为导出个人记录；在线查询走独立浏览器会话。
  - OA 仅限查询当前授权账号可见的办公通讯录字段（如姓名、部门、办公联系方式），不导出整份通讯录，不碰审批与人事流程。

## 会话复用边界

- 有效的 `session_state_path` 只能复用在**同一个账号、同一个平台**下。
- **不要跨站点拷贝 Cookie 或会话令牌**（例如把 Blackboard 的 Cookie 复制给其他站点，或把 EPAN 的 `X-LENOVO-SESS-ID` / `S` 传给无关接口）。
- 遇到验证码、二次验证或拒绝访问提示时，停下来让用户本人处理，不要绕过或死循环重试。
- 不要把 Python 凭据库里的密码注入浏览器。

## 写操作必须先经用户确认

只要会改动远端状态或本地重要文件，**执行前必须向用户说明具体目标和影响，并拿到明确确认**：

- **教务与办事**：假期离返校登记提交、选课、活动扫码签到、个人信息修改，以及接口名含 submit/save/update/delete/apply/scan 的操作。
- **作业与课程**：E 云课堂、Blackboard、Gradescope、Hydro 的文件上传、草稿保存与正式提交；提交后要回查新回执确认。
- **校邮**：发送邮件（发信前用 `show-draft` 核对收件人、主题、正文和附件）、丢弃草稿、移动邮件、改标已读/未读/星标。
- **EPAN 网盘**：
  - 以下操作必须确认：`put`、`mkdir`、`mv`、`cp`、`rm`（移入回收站）、`restore`、不带 `--dry-run` 的 `sync`（尤其带 `--delete` 时，`pull --delete` 会直接删本地文件且不进回收站）。
  - `ent`（公共空间）和 `share_in`（收到的共享）**默认按只读处理**；除非用户在当次对话中明确要求并确认影响范围，否则不要写入、删除、移动、恢复，也不要在挂载时加 `--allow-ent-write`。
  - 只读操作（`whoami`、`doctor`、`status`、`ls`、`tree`、`stat`、`du`、`search`、`revisions`、`cat`、`sync --dry-run`）可以直接跑。

## 联网测试

默认只跑离线夹具测试。需要发真实请求时，先看 [测试与校验](testing.md) 里的公开冒烟与实网只读冒烟规则。
