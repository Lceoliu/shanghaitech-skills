# 上科大 Agent Pack

这个目录放的是给 AI Agent 用的 **23 个 Skills**、安装校验脚本和开发文档，运行时不会被 Python 包 import。

想看使用示例和平台总表，先读[主 README](../README.md)；要找某项功能对应的 Skill、使用条件和限制，见[功能详表](docs/features.md)。

## 安装

### 方式一：Skills CLI（推荐给 Codex）

在仓库根目录执行（需要 Node.js 和 npm）：

```powershell
npx --yes skills add ./agent/skills --agent codex --skill "*" --yes
```

也可以把这句话直接发给 Agent 让它帮你跑：

```text
请在本仓库根目录运行 npx --yes skills add ./agent/skills --agent codex --skill "*" --yes，把上科大 Skills 安装到当前项目，并按 agent/docs/install.md 准备缺少的运行依赖。
```

### 方式二：仓库自带安装脚本

```powershell
# 查看全部可安装的 Skill
python agent/scripts/install_skills.py --list

# 安装到指定 Agent 目录（支持 codex / claude / cursor / antigravity）
python agent/scripts/install_skills.py --target codex
python agent/scripts/install_skills.py --target claude
python agent/scripts/install_skills.py --target cursor
python agent/scripts/install_skills.py --target antigravity
```

默认目标目录：

- `codex`：`~/.agents/skills`
- `claude`：`~/.claude/skills`
- `cursor`：`~/.cursor/skills`
- `antigravity`：`~/.gemini/antigravity/skills`

装好之后，直接对 Agent 说「查一下 EAMS 这学期课表」「查 EPAN 里别人共享的课件」或者调用 `$skd-campus` 即可。

## 文档索引

- [安装与首次配置账号](docs/install.md)（重点看两套核心账密：`ids` 和 `campus-mail`）
- [EPAN 网盘与挂盘实用手册](docs/epan-guide.md)
- [仓库架构与依赖方向](docs/architecture.md)
- [安全与凭据规则](docs/security.md)
- [API 接口约定](docs/api-contracts.md)
- [核心登录模块](docs/core-login.md)
- [服务组件与 `skd-epan` 客户端](docs/components.md)
- [测试与校验](docs/testing.md)

## 新增或维护 Skill

1. 平台路由清单在 [`skills/skd-campus/references/platforms.json`](skills/skd-campus/references/platforms.json)。
2. 安装脚本和结构校验脚本都从这份清单读取 Skill 列表。
3. 改完后跑一遍：

```powershell
python agent/scripts/validate_skill_layout.py
```
