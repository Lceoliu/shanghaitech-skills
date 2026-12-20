# SKD-Epan CLI 命令速查

入口命令：`skd-epan`（等价短别名：`epan`）。

## 全局参数（必须写在子命令前面）

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--credential-path PATH` | 自动检测 | 可选凭据文件路径（如 `user.secret`）；不传时优先使用 `python -m skd_login.accounts setup` 保存的系统凭据库 `ids/default`（或 `SKD_IDS_PROFILE`），其次检查 `SKD_CREDENTIAL_PATH` 与 `SKD_USERNAME` / `SKD_PASSWORD` |
| `--session-state PATH` | `~/.skd-epan/session.json` | CAS + EPAN 会话状态 JSON 路径；也可通过环境变量 `SKD_EPAN_SESSION` 指定（如存在旧版 `~/.epan-cli/session.json` 会自动迁移） |
| `--space {self,ent,share_in,share_out,all}` | `self` | 目标空间：`self` 个人、`ent` 公共、`share_in` 收到共享、`share_out` 我的共享、`all` 全部（**仅 `mount`/`serve` 支持 `all`，其他命令传 `all` 会按 `self` 处理**） |
| `--use-system-proxy` | 关闭 | 允许使用系统/环境变量 HTTP 代理（默认跳过代理直连，防止校内域名 TLS 报错） |
| `-v`, `--verbose` | 关闭 | 开启调试日志；在 `sync` 中同时控制是否显示未变更（`skip`）项 |

## 账号与体检

| 子命令 | 用法与参数 | 说明 |
|---|---|---|
| `login` | `skd-epan login [--force]` | 通过上科大 CAS SSO 登录 EPAN 并保存会话；`--force` 强制重新登录 |
| `whoami` | `skd-epan whoami [--json]` | 查看当前账号、UID、region 和存储配额（已用/总量/剩余） |
| `doctor` | `skd-epan doctor [--json]` | 体检凭据、会话、代理、EPAN 认证、Windows WebClient 限制及 `rclone`/WinFsp 状态；认证失败时退出码为 `1` |

## 浏览、搜索与版本

| 子命令 | 用法与参数 | 说明 |
|---|---|---|
| `ls` | `skd-epan ls [path] [-r\|--recursive] [--sort {name,size,mtime}] [--json]` | 列出目录内容，默认 `path=/`、`--sort name`；在 `share_in` 空间下会额外显示 `(from: ...)` |
| `tree` | `skd-epan tree [path] [--depth N]` | 以树形打印目录结构，默认 `path=/`、`--depth 2` |
| `stat` | `skd-epan stat path` | 查看单个文件或目录的 JSON 元数据（固定 JSON 输出） |
| `du` | `skd-epan du [path] [-r\|--recursive]` | 统计目录下文件数量、目录数与总大小，默认 `path=/` |
| `search` | `skd-epan search query [--mode {fulltext,path}] [--path PATH] [--type {file,dir}] [--limit N] [--json]` | 搜索文件/目录；默认 `--mode fulltext`（跨所有可访问空间搜）、`--path /`、`--limit 50`。`--mode path` 在当前 `--space` 的 `--path` 下按文件名搜 |
| `revisions` | `skd-epan revisions path [--limit N] [--json]` | 查看文件最近 30 天的历史版本，默认 `--limit 50` |
| `restore` | `skd-epan restore path rev` | 按 `revisions` 查到的 `rev` ID 恢复文件（**写操作，执行前需确认**） |

## 读取、传输、同步与文件操作

| 子命令 | 用法与参数 | 说明 |
|---|---|---|
| `cat` | `skd-epan cat path [--max-bytes N] [--encoding ENC]` | 直接把远端文本文件输出到标准输出，默认 `--max-bytes 1048576`（1 MB）、`--encoding utf-8` |
| `get` | `skd-epan get remote [local] [-r\|--recursive] [--skip-existing]` | 下载文件或目录（`-r`）；`--skip-existing` 跳过本地已存在且大小一致的文件 |
| `put` | `skd-epan put local remote [-r\|--recursive] [--skip-existing]` | 上传文件或目录（`-r`，跳过 `.` 开头隐藏文件）；**写操作，执行前需确认**。远端以 `/` 结尾时自动保留原文件名 |
| `sync` | `skd-epan sync src dst [--dry-run] [--delete]` | 单向同步，`src`/`dst` 中有且只有一个需以 `epan:` 开头；按**文件大小**比对并跳过 `.` 开头隐藏文件。不带 `--dry-run` 属于**写操作**；`--delete` 会删目标端多余文件（`pull --delete` 直接删本地文件不进回收站） |
| `mkdir` | `skd-epan mkdir path [-p\|--parents]` | 创建远端目录，`-p` 递归创建父目录（**写操作**） |
| `mv` | `skd-epan mv src dst` | 同空间内移动或重命名文件/目录（**写操作**） |
| `cp` | `skd-epan cp src dst` | 同空间内复制文件/目录到 `dst` 的父目录下（保留原文件名）（**写操作**） |
| `rm` | `skd-epan rm path` | 删除文件或目录（移入 EPAN 回收站，非彻底删除）（**写操作**） |

## WebDAV 服务与 Windows 盘符挂载

| 子命令 | 用法与参数 | 说明 |
|---|---|---|
| `serve` | `skd-epan serve [--host HOST] [--port PORT] [--read-only] [--allow-ent-write] [--cache-ttl SEC]` | 仅启动本地 WebDAV 桥接服务，不映射盘符；默认 `127.0.0.1:18765`（端口为 `0` 或被占用时自动分配空闲端口），`--cache-ttl 5.0` |
| `mount` | `skd-epan mount drive [--host HOST] [--port PORT] [--backend {auto,webclient,rclone}] [--read-only] [--allow-ent-write] [--cache-ttl SEC] [--daemon]` | 启动本地 WebDAV 并挂载为 Windows 盘符（如 `P:`）；`--backend auto` 在检测到 `rclone` + WinFsp 时优先用 `rclone`，否则用内置 WebClient；`--daemon` 后台运行并写日志到 `~/.skd-epan/mount-<盘符>.log` |
| `unmount` | `skd-epan unmount [drive] [--all]` | 卸载指定盘符并停止后台桥接进程；`--all` 卸载 `~/.skd-epan/mounts.json` 中记录的全部盘符 |
| `status` | `skd-epan status` | 查看已记录的挂载状态（`ACTIVE` / `STALE` / `DISCONNECTED`）、后端、空间、端口、PID 和启动时间 |

> 挂载/服务模式下，`--space all` 会挂载 `/self`（默认可写）、`/ent`（默认只读，需 `--allow-ent-write`）、`/share_in`（始终只读）。

## 实用示例

```powershell
# 体检与查看账号信息
skd-epan doctor
skd-epan whoami --json

# 强制刷新 CAS -> EPAN 登录
skd-epan login --force

# 列出个人空间按修改时间排序
skd-epan ls / --sort mtime

# 查收到的共享并下载某个课程目录
skd-epan --space share_in ls /
skd-epan --space share_in get /course_materials ./course_materials -r --skip-existing

# 全局搜索 PDF 或关键词
skd-epan search "report" --type file --limit 20
skd-epan --space self search "notes" --mode path --path /courses

# 先预览，再单向推送作业目录
skd-epan sync ./homework epan:/homework --dry-run
skd-epan sync ./homework epan:/homework

# 查历史版本并恢复
skd-epan revisions /homework/report.pdf
skd-epan restore /homework/report.pdf <rev-id>

# 挂载全部常用空间到 P:（后台运行）并查看状态
skd-epan --space all mount P: --daemon
skd-epan status

# 卸载 P: 或全部挂载
skd-epan unmount P:
skd-epan unmount --all

# 安装 WinFsp + rclone 解除 WebClient 50 MB 限制
winget install WinFsp.WinFsp Rclone.Rclone
skd-epan --space all mount P: --backend rclone --daemon
```
