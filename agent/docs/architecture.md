# 架构说明

这个仓库由 **3 个 Python 运行时包** 和 **1 个 `agent/` 技能文档包** 组成。

## 三个运行时包

| 包名 | 源码位置 | 职责 |
| --- | --- | --- |
| `skd-login` | `src/skd_login/` | 最小登录核心：CAS/EAMS 登录、会话持久化、系统凭据库配置工具（`skd_login.accounts`）、验证码钩子、线程安全封装 |
| `skd-login-components` | `packages/skd-login-components/` | 校园服务适配器：EAMS 课表/考试/培养方案/成绩与评教、Blackboard、E 云课堂、Gradescope、统一 DDL 与 ICS 导出、eGate 服务目录、学生信息、假期登记、旧版 eGate |
| `skd-epan` | `packages/skd-epan/` | EPAN（Lenovo Filez）网盘工具：复用 `skd-login` CAS SSO，提供 `skd-epan` / `epan` CLI、单向 `sync`、30 天历史版本、本地 WebDAV 桥接与 Windows 挂盘 |

## `agent/` 目录（运行时不 import）

`agent/` 下面放的是面向 AI Agent 的内容和配套脚本：

- `agent/docs/`：使用说明、安全规则、接口约定、测试方式和 EPAN 手册。
- `agent/skills/`：23 个可安装的 Skill 目录（含 5 个通用入口、16 个平台 Skill、2 个底层开发 Skill）。
- `agent/scripts/`：`install_skills.py`（安装 Skill）和 `validate_skill_layout.py`（校验文档与清单结构）。

## `skd-campus` 清单路由

统一入口 `skd-campus` 依据 [`agent/skills/skd-campus/references/platforms.json`](../skills/skd-campus/references/platforms.json) 做路由：

- 清单记录每个平台的 `id`、`name`、`aliases`、鉴权模式（`ids` / `account` / `site_account` / `public` / `public_or_ids` / `agent_token`）、对应 `skill` 和读写范围（以及可选的 `submission_skill`）。
- 路由器只返回元数据，本身不打开网页、不碰凭据、不执行业务操作。
- `install_skills.py` 和 `validate_skill_layout.py` 也读取同一份 `platforms.json`，保证清单、可安装 Skill 和文档结构保持一致。

### 扩展示例：课程自建平台

[SI100B Studio](../skills/skd-si100b-studio/SKILL.md) 使用独立的临时令牌。把自包含的 Skill 放在 `agent/skills/`，在清单中注册别名、`auth`、`reads` 和 `writes`，标记为 `packaged`，就能被路由器和安装器发现。它没有 `submission_skill`，所以不会接管正式提交。接入同类平台不用修改统一登录核心；可参考[路由与安装测试](../../tests/test_campus_pack.py)和[学生接口测试](../../tests/test_si100b_studio.py)。

## 依赖方向

```text
agent/docs & agent/skills  -->  skd-login / skd-login-components / skd-epan
skd-login-components       -->  skd-login
skd-epan                   -->  skd-login
skd-login                  -->  不依赖任何上层包
```

`skd-login` 严禁 import `skd_login_components` 或 `skd_epan`。每个校外站点或独立账号平台的会话逻辑都放在各自适配器里，不往 `skd-login` 核心塞业务逻辑。
