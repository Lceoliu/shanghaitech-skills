# API 接口约定

## 核心登录包：`skd-login`

导入方式：

```python
from skd_login.core import SKDLoginClient
```

（顶层 `skd_login` 也导出 `SKDLoginClient` 和线程安全封装 `ThreadSafeClient`。）

约定：

- `SKDLoginClient.restore_or_login()` 负责恢复已有会话或在失效时重新登录，返回是否成功。
- `SKDLoginClient.session` 是底层 `requests.Session`，可直接传给上层校园组件复用。
- `SKDLoginClient.save_session_state()` 默认只保存 Cookie，不把密码写进会话文件。
- `skd-login` 核心模块绝不调用 `skd_login_components` 或 `skd_epan`。

## 校园服务组件包：`skd-login-components`

约定：

- 需要校内 CAS 鉴权的函数/客户端一律显式接收已有的 `SKDLoginClient`，不在内部偷偷创建隐藏登录客户端。
- 返回结果优先使用 dataclass，常用字段尽量稳定；原始上游数据按需保留在 `raw` 字段里。
- 会改动平台状态的操作必须单独命名，并在文档里标清楚需要确认。

## EPAN 网盘包：`skd-epan`

导入方式：

```python
from skd_epan import (
    EpanClient,
    EpanEntry,
    EpanError,
    EpanRevision,
    EpanSearchHit,
    EpanUserInfo,
    SyncAction,
)
```

约定：

- `EpanClient` 内部复用 `skd_login.core.SKDLoginClient` 完成 CAS → EPAN SSO 换取会话令牌，默认跳过系统代理（`no_proxy=True`）。
- 会话默认保存到 `~/.skd-epan/session.json`（可用 `SKD_EPAN_SESSION` 或 `session_state_path` 覆盖）。
- `space` 参数取值为 `"self"`、`"ent"`、`"share_in"`、`"share_out"`（`"all"` 仅用于 WebDAV 挂载与 `serve` 模式）。
- 接口异常统一抛出 `EpanError`（含 `status_code` 和可选 `payload`）。

## 统一截止时间结构：`DeadlineItem`

所有作业 DDL 来源（E 云课堂、Blackboard、Gradescope、Hydro、本地 NextDDL 快照）统一转成 `skd_login_components.deadlines.DeadlineItem`：

```python
DeadlineItem(
    id="stable uuid",          # 由 uuid5(NAMESPACE_URL, stable_key) 生成
    title="HW 1",
    course="CS 101",
    due=1781971140,            # Unix 秒级时间戳
    platform="blackboard",     # manual / blackboard / ecourse / gradescope / hydro / unknown
    updated_at=1781880000,
    status="Attemptable",
    url="https://...",
    submitted=False,
    raw={...},
)
```

配套工具函数：

- `DeadlineItem.build(...)`：按 `stable_key`（或平台+课名+标题+截止时间）生成稳定 ID。
- `dedupe_deadlines(items)`：按 `id` 去重并按截止时间排序。
- `filter_deadlines(items, query=..., platform=..., status=..., submitted=..., updated_after=...)`：按条件筛选。
- `render_deadlines_ics(items)`：导出为 ICS 日历文本。
