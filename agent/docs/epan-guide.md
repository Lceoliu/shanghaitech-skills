# EPAN 网盘与挂盘实用手册

这篇文档按常见场景整理 `skd-epan`（短别名 `epan`）的用法和排障步骤。文中的路径都是通用示例（如 `/courses/notes.md`、`/homework/report.pdf`、`/course_materials`），换成你自己的目录即可。

> **最容易踩的坑**：全局参数（`--space`、`--credential-path`、`--session-state`、`--use-system-proxy`、`-v/--verbose`）必须写在**子命令前面**。
> - 正确：`skd-epan --space share_in ls /`
> - 错误：`skd-epan ls / --space share_in`

## 先做一次账号配置和体检

`skd-epan` 直接复用 `skd-login` 的统一身份认证（`ids/default`，存系统凭据管理器）：

```powershell
# 首次配置（只需跑一次；已跑过 setup 的话不用重复）
python -m skd_login.accounts setup
# 查看账号状态（不会显示密码）
python -m skd_login.accounts status

# 体检 EPAN 环境、登录态、代理、WebClient 和 rclone/WinFsp
skd-epan doctor
```

如果你有多套 IDS 档案，可以用环境变量 `SKD_IDS_PROFILE` 指定；只有历史脚本或临时场景才需要显式传 `--credential-path` 或 `SKD_USERNAME` / `SKD_PASSWORD`。

## 场景 1：找别人共享给自己的课程资料

老师或助教通过 EPAN 共享过来的文件夹在 `share_in` 空间里。你可以先列根目录，也可以直接全局搜关键词。

```powershell
# 看看有哪些共享目录，同时显示是谁共享的（from: ...）
skd-epan --space share_in ls /

# 全局全文搜索（默认 mode=fulltext，会自动搜所有可访问空间）
skd-epan search "slides"

# 只搜文件，最多返回 20 条，输出 JSON 方便脚本或 Agent 处理
skd-epan search "lecture" --type file --limit 20 --json

# 或者限定在 share_in 空间下按文件名/路径搜索
skd-epan --space share_in search "hw" --mode path --path /
```

找到目标后，先看目录树和体积，确认不是几个 GB 的录像再整目录下载：

```powershell
# 看目录树（默认深度 2）
skd-epan --space share_in tree /course_materials --depth 3

# 统计文件数和总大小
skd-epan --space share_in du /course_materials -r

# 下载单个文件
skd-epan --space share_in get /course_materials/notes.md ./notes.md

# 递归下载整个目录，跳过本地已存在且大小相同的文件
skd-epan --space share_in get /course_materials ./local_course -r --skip-existing
```

只是想看一眼小文本文件（比如 Markdown 或 README），不用先下载，直接 `cat`：

```powershell
skd-epan --space share_in cat /course_materials/notes.md
# 超过默认 1 MB 可加 --max-bytes；编码不对可加 --encoding gbk
```

## 场景 2：把本地目录单向同步到网盘

`sync` 是**单向同步**，源和目标**有且只有一个**必须以 `epan:` 开头：

- 本地 → 网盘（push）：`skd-epan sync ./homework epan:/homework`
- 网盘 → 本地（pull）：`skd-epan sync epan:/homework ./homework`

**建议永远先加 `--dry-run` 预览改动，核对无误再正式执行：**

```powershell
# 第一步：预览变更（不会真的改网盘）
skd-epan sync ./homework epan:/homework --dry-run

# 如果想连未变更（skip）的文件也列出来，在子命令前加 -v
skd-epan -v sync ./homework epan:/homework --dry-run

# 第二步：确认没问题，正式同步
skd-epan sync ./homework epan:/homework
```

三个容易踩坑的地方：

1. **按文件大小比对**：如果改了几个字但总字节数正好没变，`sync` 会当成未变更跳过。此时用 `skd-epan put ./homework/report.pdf /homework/report.pdf` 手动覆盖上传。
2. **默认跳过隐藏文件**：本地目录下以 `.` 开头的文件（如 `.DS_Store`、`.gitignore`）在 `sync` 和 `put -r` 时会自动跳过。
3. **慎用 `--delete`**：`--delete` 会删掉目标端多出来的文件（push 时移入 EPAN 回收站；pull 时**直接删除本地文件，不进回收站**）。一定要用时务必先 `--dry-run` 看清每一行删除记录。

## 场景 3：误覆盖后查 30 天历史版本并恢复

如果不小心把 `/homework/report.pdf` 覆盖成了旧稿或空文件，EPAN 会保留最近 30 天的历史版本，可以直接在命令行查并恢复：

```powershell
# 1. 列出历史版本（默认最多 50 条）
skd-epan revisions /homework/report.pdf
# 加 --json 方便脚本处理
skd-epan revisions /homework/report.pdf --json

# 2. 确认目标 rev ID 后恢复
skd-epan restore /homework/report.pdf <你的-rev-id>
```

如果是误删文件（比如跑了 `skd-epan rm`），它不会立刻永久消失，而是被移入了 **EPAN 回收站**。需要还原时，打开 EPAN 网页版的回收站恢复即可。

## 场景 4：在 Windows 上挂成 `P:` 盘并处理大文件

挂盘的原理是在本机起一个 `127.0.0.1:18765`（端口占用会自动换空闲端口）的 WebDAV 桥接服务，再用 Windows 内置 WebClient 或 `rclone + WinFsp` 映射成盘符。

### 常用挂载命令

```powershell
# 后台挂出全部常用空间到 P:（包含 /self、/ent、/share_in）
skd-epan --space all mount P: --daemon

# 只挂个人空间，前台运行（按 Ctrl+C 自动卸载并退出）
skd-epan mount P:

# 挂成只读模式（适合翻阅资料防手滑）
skd-epan --space all mount P: --read-only --daemon

# 查看挂载状态、后端、端口与 PID
skd-epan status

# 卸载指定盘符 / 卸载所有已记录的盘符
skd-epan unmount P:
skd-epan unmount --all
```

后台挂载的日志写在 `~/.skd-epan/mount-<盘符>.log`（如 `~/.skd-epan/mount-P.log`），挂载记录存在 `~/.skd-epan/mounts.json`。`--space all` 仅对 `mount` 和 `serve` 有效，其他 CLI 子命令传 `all` 会回退成 `self`。

挂载后的读写权限：

- `/self`：默认可读写（除非加了 `--read-only`）。
- `/ent`（公共空间）：**默认只读**，只有显式加 `--allow-ent-write`（且没加 `--read-only`）才可写。
- `/share_in`（收到的共享）：**始终只读**。

### WebClient 约 50 MB 限制 vs `WinFsp + rclone`

`mount` 的 `--backend` 默认是 `auto`：检测到 `rclone` 和 `WinFsp` 都装了就自动走 `rclone`，否则退回 Windows 内置 `webclient`。

| 对比项 | Windows WebClient（内置） | `rclone + WinFsp`（推荐） |
| --- | --- | --- |
| 额外安装 | 不用，开箱即用 | 安装一次 |
| 单文件大体积读取（> 50 MB） | 默认受注册表限制（约 50 MB），容易读失败 | 无 50 MB 限制，支持 VFS 写入缓存 |
| 适用场景 | 临时看文档、课件、代码 | 常打开视频、数据集、大压缩包 |

推荐装一套 `WinFsp + rclone`：

```powershell
winget install WinFsp.WinFsp Rclone.Rclone
```

装完重开终端，跑 `skd-epan doctor` 确认 `Selected backend: rclone`。也可以显式指定：

```powershell
skd-epan --space all mount P: --backend rclone --daemon
```

> 不想装 `WinFsp + rclone` 又偶尔要拉超过 50 MB 的文件？直接跑 `skd-epan get /courses/bigfile.zip ./bigfile.zip` 就行，CLI 直连存储节点，不走 WebClient。

## 常见问题排查

### 先跑 `skd-epan doctor`

`doctor` 会一次性输出：

- Python 版本和操作系统
- `ids_profile` 及是否已在系统凭据库配置（`ids_profile_configured`）
- 是否设置了 `credential_path` 或 `SKD_USERNAME` / `SKD_PASSWORD`（`credential_env`）
- 会话文件 `~/.skd-epan/session.json` 是否存在
- 是否跳过系统代理直连（`no_proxy_enabled`）以及系统是否配了代理
- EPAN 登录认证是否通过（`auth_ok`，失败时退出码为 `1`）
- Windows WebClient 服务状态及当前单文件读取上限（≤ 约 60 MB 时会给出提示）
- `rclone` / `WinFsp` 安装情况和自动选中的挂载后端

### 代理导致 TLS / SSL 报错或连接超时

- `skd-epan` **默认跳过系统代理**（直连校园网/公网），通常不会被电脑上的代理软件影响。
- 如果手动加了 `--use-system-proxy` 后报 TLS 证书错误或超时，去掉它重试。
- 反之，如果你所在的网络必须走 HTTP 代理才能访问学校服务器，加上 `--use-system-proxy` 再测 `skd-epan doctor`。

### WebClient 挂载失败

1. 看 `doctor` 里的 WebClient 状态，正常应该是 `RUNNING` 或 `STOPPED (trigger-starts on demand)`。如果是禁用（Disabled），在「服务（`services.msc`）」里把 `WebClient` 改回「手动」或「自动」。
2. 确认盘符（如 `P:`）没被本地盘或旧映射占用；先跑 `skd-epan status` 和 `skd-epan unmount P:` 清理旧记录。
3. 还是不行就直接装 `WinFsp + rclone`，用 `--backend rclone` 绕开 WebClient。

### 会话过期或状态异常

- 普通请求遇到 HTTP 401（非上传请求）时，客户端会自动用本地 CAS 会话或已配置的 IDS 凭据做 SSO 续期，不用手动干预。
- 刚改过上科大统一身份认证密码，或者缓存会话彻底失效时，强制刷一次登录：
  ```powershell
  skd-epan login --force
  ```
- 如果 `skd-epan status` 显示 `STALE`（进程已退出）或 `DISCONNECTED`（进程还在但盘符没了），先跑 `skd-epan unmount P:` 清理残留记录，再重新挂载；详细报错看 `~/.skd-epan/mount-P.log`。
