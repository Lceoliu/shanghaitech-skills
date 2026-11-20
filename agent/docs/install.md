# Install

## Minimal Login

Use this for agents that only need authentication and session management:

```bash
pip install skd-login
```

Imports:

```python
from skd_login.core import SKDLoginClient
```

## Full Campus Components

Use this only when the agent needs course, Blackboard, portal, holiday, profile,
or deadline features:

```bash
pip install skd-login-components
```

Convenience install:

```bash
pip install "skd-login[components]"
```

Imports:

```python
from skd_login_components.course import fetch_course_timetable
from skd_login_components.blackboard import BlackboardClient
```

## Local Development

```bash
pip install -e ".[dev]"
pip install -e packages/skd-login-components
```

## Skills

把[总 README 的安装指令](../README.md#安装)发给 Agent。它会从本地 checkout
用 [Skills CLI](https://github.com/vercel-labs/skills) 把各 Skill 安装到当前项目的
`.agents/skills/`；需要 Node.js 和 npm，不需要运行仓库的 Python 安装脚本。

如果使用需要 Python 组件的 Skill，Agent 可以在本仓库根目录准备运行依赖：

```sh
python -m pip install -e ".[accounts]" -e packages/skd-login-components
```

这是安装运行依赖，不会注册 Skill。在已经满足依赖的环境里不用重复运行。

## 首次配置账号

只在自己的交互式终端运行需要的配置命令；账号和密码由命令在本地接收，密码不显示。
账号档案不填密码，密码存 Windows 凭据管理器、macOS 钥匙串或 Linux Secret Service。
不要把密码、验证码或 Cookie 发给 Agent。

```sh
python -m skd_login.accounts configure ids
python -m skd_login.accounts configure campus-mail
python -m skd_login.accounts configure hydro --profile COURSE --url https://your-hydro.example/d/DOMAIN
python -m skd_login.accounts configure piazza
python -m skd_login.accounts configure gradescope
```

如果已有 edge-email，不用再绑定校邮密码：用校邮 Skill 的
`campus_mail.py bind-edge "<现有 client.json>"` 一次保存配置路径。没接邮件助手时，官方 IMAP 仍可用来只读查询。

只给使用的平台做一次配置。校邮用[学校 IMAP 手册](https://it.shanghaitech.edu.cn/2025/0619/c13047a1112015/page.htm)要求的客户端专用密码。
Hydro 按课名/站点选 `--profile`，可填实例的根 URL 或 `/d/DOMAIN`，不会替你假定域名。
`check PROVIDER --profile NAME` 检查本地绑定，不联网；失效时只重新配置对应档案。
默认 IDS 档案供 Python 客户端使用；有多个档案时通过 `SKD_IDS_PROFILE` 指定。
OA 沿用该浏览器的 IDS 登录，OpenSIST 沿用其独立站内登录；不从 Python 凭据库注入浏览器。
