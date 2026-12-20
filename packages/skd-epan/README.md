# skd-epan

上海科技大学 EPAN（Lenovo Filez）网盘的命令行与 Windows 挂盘工具，底层复用 `skd-login` 统一身份认证。

安装后同时提供 `skd-epan` 和短别名 `epan` 两个命令。

## 安装

在统一仓库根目录执行：

```powershell
python -m pip install -e ".[accounts]" -e ./packages/skd-epan
```

如果只需要单独开发本包，也可在本仓库装完 `skd-login` 后执行 `python -m pip install -e ./packages/skd-epan`。

## 首次使用

先配置一次统一身份认证（密码进系统凭据管理器，不存明文），再跑体检：

```powershell
python -m skd_login.accounts setup
skd-epan doctor
```

常用操作示例：

```powershell
# 查看账号与空间配额
skd-epan whoami

# 浏览共享空间并全文搜索
skd-epan --space share_in ls /
skd-epan search "slides"

# 先预览再单向同步目录
skd-epan sync ./homework epan:/homework --dry-run
skd-epan sync ./homework epan:/homework

# 查 30 天历史版本
skd-epan revisions /homework/report.pdf

# Windows 后台挂载 /self、/ent、/share_in 到 P: 盘
skd-epan --space all mount P: --daemon
skd-epan unmount P:
```

> 全局参数（`--space`、`--credential-path`、`--session-state`、`--use-system-proxy`、`-v/--verbose`）必须写在子命令前面。

## 更多文档

- 场景指南、WebClient 50 MB 限制与 `WinFsp + rclone`、常见问题排查：[agent/docs/epan-guide.md](../../agent/docs/epan-guide.md)
- 给 AI Agent 用的技能说明：[agent/skills/skd-epan/SKILL.md](../../agent/skills/skd-epan/SKILL.md)
- 全部子命令速查：[agent/skills/skd-epan/references/cli-reference.md](../../agent/skills/skd-epan/references/cli-reference.md)

## 许可

MIT License。
