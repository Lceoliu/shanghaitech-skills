# 安装与首次配置账号

## 安装 Python 依赖

使用 Python 3.10 或更高版本，在仓库根目录安装核心登录、系统凭据库、GenAI、校园服务、消息中心和 EPAN：

```powershell
python -m pip install -e ".[accounts,genai]" -e "./packages/skd-login-components[full]" -e ./packages/skd-epan
```

[GenAI 文本对话](../skills/skd-genai/SKILL.md) 默认使用本机 Chrome；不用时可将 `.[accounts,genai]` 换成 `.[accounts]`。校邮 `setup-imap` 另需 Chromium，见下文。

如果只需要最小化的 CAS/EAMS 登录核心，不装校园服务组件和 EPAN：

```powershell
python -m pip install -e .
```

需要跑离线测试时，再给根包加上 `dev` 选项（例如 `python -m pip install -e ".[accounts,dev]"`）。如果需要验证码识别插件，可以额外装 `".[captcha]"`（对应 `ddddocr`）。

装完之后，`skd-epan`（短别名 `epan`）CLI 会自动进你的 Python 脚本目录。

### 可选依赖：课程回放截取与语音转写（`skd-replay`）

- **`ffmpeg`**：按时间区间截取回放视频或提取紧凑音频（16kHz 单声道 MP3）时需要系统里能调用 `ffmpeg`。
- **语音转写（按需三选一）**：`skd-replay transcript` 会优先读网站内置转写和摘要，网站没有时才会下音频并调用转写。不装下面这些也能正常查回放链接和下载音频文件：
  1. 本地快速版：`python -m pip install faster-whisper`
  2. 原版 Whisper：`python -m pip install openai-whisper`
  3. OpenAI 兼容接口：仅在获准上传音频后显式传 `--asr-backend openai-api`。使用 `SKD_ASR_API_KEY` 和可选的 `SKD_ASR_BASE_URL`；两者都未设置时才用 `OPENAI_API_KEY` 和 `OPENAI_BASE_URL`。服务地址默认 `https://api.openai.com/v1`，`SKD_ASR_MODEL` 默认 `whisper-1`。GenAI 本机适配器不提供语音转写。

- **校邮 `setup-imap` 辅助生成专用密码**：会打开可见浏览器窗口，上面的 `[full]` 已包含 Playwright，首次使用前执行 `python -m playwright install chromium`。

## Skills

按 [agent/README.md 的安装小节](../README.md#安装) 把 `agent/skills/` 装到你的 Agent 里（支持 `npx --yes skills add ./agent/skills --agent codex --skill "*" --yes`，或者 `python agent/scripts/install_skills.py --target codex|claude|cursor|antigravity`）。

注意：安装 Skills 只是把技能说明书和辅助脚本放进 Agent 目录，**不会**自动安装上面的 Python 依赖，也不会启动任何后台轮询任务。如果环境里已经有对应的 Python 包，不用重复运行 `pip install`。

## 首次配置账号

所有账号配置都在**你自己的交互式本地终端**里完成，密码输入时不回显，直接存进操作系统凭据库（Windows 凭据管理器 / macOS 钥匙串 / Linux Secret Service）。不要把密码、验证码或 Cookie 贴到聊天窗口里，也不要通过管道喂给命令。

配置文件只记录用户名和站点地址，保存在：

- Windows：`%LOCALAPPDATA%\ShanghaiTechSkills\accounts\<provider>\<profile>.json`
- Linux / macOS：`~/.config/shanghaitech-skills/accounts/<provider>/<profile>.json`（遵循 `XDG_CONFIG_HOME`）
- 可通过环境变量 `SKD_ACCOUNTS_DIR` 自定义位置。

### 日常只要配两套核心账密

```powershell
python -m skd_login.accounts setup
```

`setup` 会依次引导你配两套账号：

1. **IDS 统一身份认证（`ids/default`）**：EAMS 教务、Blackboard、E 云课堂、课程回放（ELRC）、EPAN 网盘、GenAI、eGate、OA 全都用这一套。
2. **上科大校邮（`campus-mail/default`）**：只有校邮的网页/IMAP 密码跟 IDS 不同。可以直接填[学校 IMAP 手册](https://it.shanghaitech.edu.cn/2025/0619/c13047a1112015/page.htm)里生成的 16 位客户端专用密码；如果手头只有网页登录密码，也可以先填进去，然后跑下面这条命令辅助生成并保存 IMAP 专用密码：

```powershell
python agent/skills/skd-campus-mail/scripts/campus_mail.py setup-imap
```

`setup-imap` 会打开可见浏览器自动填入账号密码；如果弹出短信二次验证或验证码，只需你在浏览器窗口里手动完成。脚本先用新密码只读验证 IMAP 登录。成功后才把原网页密码备份到 `campus-mail-web`，把新密码写入 `campus-mail`；失败则保持本机档案不变。

如果暂时不想配校邮，可以直接回车跳过，或者加 `--skip-mail`：

```powershell
python -m skd_login.accounts setup --skip-mail
```

随时可以用 `status` 看一眼当前配了哪些账号（只显示元数据与凭据是否存在，不输出密码）：

```powershell
python -m skd_login.accounts status
# 给脚本用可以加 --json
python -m skd_login.accounts status --json
```

### 如果你已经有 `edge-email`

不需要再配校邮 IMAP 密码。直接绑定现有的 `client.json` 路径即可（只保存本地路径，不复制令牌）：

```powershell
python agent/skills/skd-campus-mail/scripts/campus_mail.py bind-edge "<现有 client.json>"
```

也支持通过环境变量 `EMAIL_HELPER_CLIENT_CONFIG` 或单次参数 `--edge-config PATH` 指定。没有绑定 `edge-email` 时，校邮 Skill 会退回官方只读 IMAP 查近期收件箱。

### 按需选配（用到再配）

下面这些是校外或独立课程平台，**平时不用配置**；某门课真用到了，再单独执行对应命令：

```powershell
# Piazza（独立账号，只读查帖）
python -m skd_login.accounts configure piazza

# Gradescope（独立账号）
python -m skd_login.accounts configure gradescope

# Hydro OJ（按课程/站点指定 --profile 和 HTTPS 实例地址，可带 /d/DOMAIN）
python -m skd_login.accounts configure hydro --profile COURSE --url https://your-hydro.example/d/DOMAIN
```

单独检查或删除某个本地配置（不联网）：

```powershell
python -m skd_login.accounts check ids
python -m skd_login.accounts check hydro --profile COURSE
python -m skd_login.accounts forget piazza
```

### SI100B Studio（按需）

不用为这门课配置 IDS。进入 `agent/skills/skd-si100b-studio` 后，本人在终端运行 `python -X utf8 scripts/studio.py connect`，按提示输入课程 HTTPS 根地址和首页签发的短期令牌。只装这个 Skill、课程证书、训练预览和撤销方式见[连接指南](../skills/skd-si100b-studio/references/usage.md)。

### 其他补充

- **多套 IDS 档案**：默认读取 `ids/default`；如果配了多个 IDS 档案，可以用环境变量 `SKD_IDS_PROFILE` 指定。
- **OA 与 OpenSIST**：OA 在线通讯录直接复用浏览器里的 IDS 登录态，OpenSIST Skill 只读取你指定的本地快照，站内查询需本人在浏览器完成；仓库不会把 Python 凭据库里的密码注进浏览器。
- **CourseBench 与 iTechX**：公开站点，免登录，不需要配置任何账号。
