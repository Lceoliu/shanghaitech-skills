---
name: skd-epan
description: 连接、搜索、同步和通过 CLI 挂载上海科技大学 EPAN（Lenovo Filez）网盘。用于查询个人空间、公共空间与收到的共享文件、下载/上传/同步资料、查看历史版本以及在 Windows 上挂载 EPAN 盘符。
---

# SKD-Epan Skill

使用 `skd-epan`（或简短别名 `epan`）CLI 操作上海科技大学 EPAN（Lenovo Filez）网盘。完整参数与命令速查见 [references/cli-reference.md](references/cli-reference.md)。

## 前置条件与认证

1. 先跑 `skd-epan doctor`，一次性检查 CLI、IDS 档案状态、会话文件、代理、登录态、Windows WebClient 和 `rclone`/WinFsp。
2. 认证复用 `skd-login` 系统凭据库（优先顺序从高到低）：
   - 显式 `--credential-path <文件>` 或环境变量 `SKD_CREDENTIAL_PATH`（仅用于旧脚本兼容）；
   - 系统凭据库中的 IDS 档案：先在用户本地终端运行 `python -m skd_login.accounts setup`（或 `python -m skd_login.accounts configure ids`）保存 `ids/default`；有多套档案时用环境变量 `SKD_IDS_PROFILE` 指定；
   - 环境变量 `SKD_USERNAME` 与 `SKD_PASSWORD`（兜底）。
   - 如果本地还没配置账号，提醒用户在自己的交互式终端执行 `python -m skd_login.accounts setup`，不要向用户索要密码。
3. 会话复用：CAS 与 EPAN 的登录态保存在 `~/.skd-epan/session.json`（可用 `SKD_EPAN_SESSION` 或 `--session-state` 覆盖；如存在旧版 `~/.epan-cli/session.json` 会自动迁移）。
   - **不要重复登录**：正常命令会自动复用有效会话，遇到 401（非上传请求）也会自动续期。只有明确需要强制重登时才用 `skd-epan login --force`。
4. **全局参数必须写在子命令前面**，例如：
   - 正确：`skd-epan --space share_in ls /`
   - 错误：`skd-epan ls / --space share_in`
5. 默认跳过系统代理（`no_proxy=True`），避免访问校内域名时因代理导致 TLS 报错；仅在用户网络环境确实需要代理时加 `--use-system-proxy`。

## 常用工作流

1. **先做只读探测，再动手**：
   - 先用 `whoami`、`status`、`doctor`、`ls`、`tree`、`du`、`stat`、`search`、`revisions`、`cat` 确认目标路径、空间（`self`/`ent`/`share_in`/`share_out`）、文件大小与现状。
   - 机器解析时优先加 `--json`（支持 `whoami`、`doctor`、`ls`、`search`、`revisions`；`stat` 固定输出 JSON）。
   - 查收到的共享资料时用 `--space share_in`，或直接用 `skd-epan search "<关键词>"`（默认 `fulltext` 会跨所有可访问空间搜）。
2. **上传/同步前先预览**：
   - 执行 `sync` 前，**务必先运行带 `--dry-run` 的命令**（如 `skd-epan sync ./dir epan:/dir --dry-run`），把变更清单展示给用户。
   - 提醒用户：`sync` 按文件大小比对，且跳过以 `.` 开头的隐藏文件。
3. **大文件与挂载**：
   - 在 Windows 上挂载盘符用 `skd-epan --space all mount P: --daemon`（`/self`、`/ent`、`/share_in`）；卸载用 `skd-epan unmount P:`。
   - `all` 空间仅对 `mount` 和 `serve` 有效，其他 CLI 子命令传 `all` 会回退为 `self`。
   - 如果需要读写超过 ~50 MB 的大文件且用户未安装 `WinFsp + rclone`，优先直接用 `skd-epan get/put/sync` CLI 传输，或建议安装 `winget install WinFsp.WinFsp Rclone.Rclone`。

## 安全红线（必须遵守）

1. **严禁泄露敏感信息**
   - 绝对不要把密码、Cookie、`X-LENOVO-SESS-ID`、`S` token、`session.json` 内容或任何凭据文件正文写进代码、日志、命令行参数、聊天回复或 Git 提交中。
   - 如果需要排查登录失败，只报告 `doctor` 的状态摘要或错误类型，不要打印凭据文件内容。
2. **先读后写，写入必须确认**
   - **可直接执行的只读操作**：`whoami`、`doctor`、`status`、`ls`、`tree`、`stat`、`du`、`search`、`revisions`、`cat`、`sync --dry-run`。
   - **执行前必须获得用户明确确认的操作**：
     - 上传/覆盖：`put`
     - 创建目录：`mkdir`
     - 移动/重命名/复制：`mv`、`cp`
     - 删除：`rm`（会移入 EPAN 回收站，但仍需确认）
     - 版本恢复：`restore`
     - 正式同步：不带 `--dry-run` 的 `sync`（带 `--delete` 时更要高亮提醒：`pull --delete` 会**直接删除本地文件**，不进回收站）
     - 挂载管理（若会改动用户盘符或启用 `--allow-ent-write`）：先说明盘符、空间与权限，再执行。
3. **公共空间与共享空间默认只读**
   - `ent`（公共空间）和 `share_in`（收到的共享）默认一律按**只读**处理。
   - 除非用户在当次对话中明确要求且确认了影响范围，否则不要向 `ent` 或 `share_in` 执行写入、删除、移动或恢复操作，也不要擅自在挂载时加 `--allow-ent-write`。
4. **隐私注意**
   - 回复中不要随意回显与任务无关的私人文件名、他人姓名或个人账号细节。

## 参考资料

- 全部全局参数、22 个子命令速查表及常用示例：[references/cli-reference.md](references/cli-reference.md)
- 场景指南与常见问题排查：[../../docs/epan-guide.md](../../docs/epan-guide.md)
