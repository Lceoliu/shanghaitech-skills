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

## GenAI

这是本人在本机使用的[网页文本对话](../skills/skd-genai/SKILL.md)适配器，不是学校发放的 API 凭据或共享服务。正式 API 的申请方式见[学校平台说明](https://it.shanghaitech.edu.cn/GenAIpt/list.htm)。

在仓库根目录装好 `python -m pip install -e ".[accounts,genai]" openai`，准备本机 Chrome 和 IDS 档案。将下面示例存成 `my_agent.py`，执行 `python agent/skills/skd-genai/scripts/openai_api.py --run python my_agent.py`。只有最后的对话调用会发送示例问题。

```python
import os
from openai import OpenAI

client = OpenAI(max_retries=0, timeout=210)
print([model.id for model in client.models.list()])
reply = client.chat.completions.create(
    model=os.environ["OPENAI_MODEL"],
    messages=[{"role": "user", "content": "求 17 与 23 的积，只回复整数。"}],
)
print(reply.choices[0].message.content)
```

- **允许的模型**：默认只放行 `DeepSeek-V4.1-Flash`。用 `--model "模型名"` 指定，可重复；`--all-models` 开放官网当次列出的全部模型。放在 `--run` 前。切换前先核对官网说明和数据出校范围。服务不会用其他模型替补。
- **本机接入**：`--run` 在随机回环端口启动，临时密钥仅传给子进程，程序退出即关闭。独立运行时先在本机给服务进程设置 `SKD_GENAI_KEY`（随机 URL 安全字符，至少 24 位），客户端把同一密钥设为 `OPENAI_API_KEY`，`OPENAI_BASE_URL=http://127.0.0.1:8765/v1`。可用 `--port` 改端口。
- **Codex**：`python agent/skills/skd-genai/scripts/openai_api.py --codex`。也可在 `--codex` 后加 `exec --ephemeral -s read-only "问题"`。临时 provider 使用 Responses HTTP SSE，不写全局配置。未知模型元数据警告不表示调用失败。沙箱和工具审批由 Codex 管理；交互式批准不可用时，不自动改权限。

| 接口 | 约定 |
| --- | --- |
| `GET /v1/models`、`GET /v1/models/{id}` | 返回当次允许使用的模型。所有端点需要 Bearer 认证。 |
| `POST /v1/chat/completions` | `messages` 接受文本、`file` 块和工具历史；`stream=true` 输出增量，以 `[DONE]` 结束。 |
| `POST /v1/responses` | `input` 接受字符串、消息、函数调用和结果；可用 `instructions`、`previous_response_id`、`store`、`stream`。SSE 依次返回创建、内容增量和结束事件。 |
| `GET/DELETE /v1/responses/{id}` | 默认在内存保留最近 32 份响应与文本历史，`store=false` 不留。 |
| `POST/GET /v1/files`、`GET/DELETE /v1/files/{id}`、`GET /v1/files/{id}/content` | multipart 文件先存本机内存；用 `file_id` 引用时才通过官网上传。单文件 10 MiB，合计 64 MiB。支持 PDF、DOCX、TXT、CSV、XLS(X)、PPT(X)、HTML、Markdown、JSON、log。 |

流式读文件（只使用你确认允许发送的文档）：

```python
with open("notes.txt", "rb") as f:
    doc = client.files.create(file=f, purpose="user_data")
try:
    with client.responses.stream(
        model=os.environ["OPENAI_MODEL"], store=False,
        input=[{"role": "user", "content": [
            {"type": "input_file", "file_id": doc.id},
            {"type": "input_text", "text": "概括讲义的三个要点。"},
        ]}],
    ) as stream:
        for event in stream:
            if event.type == "response.output_text.delta":
                print(event.delta, end="", flush=True)
finally:
    client.files.delete(doc.id)
```

**工具往返**：支持 `function` 和命名空间中的函数、`tool_choice`、`parallel_tool_calls`。模型按约定生成 JSON，适配器按白名单与 JSON Schema 校验后再发出调用，因此不会提前执行未完成的参数。函数由客户端执行，不由适配器运行。Responses 把结果以 `{"type":"function_call_output","call_id":call.call_id,"output":"..."}` 放入下一次 `input`，同时传 `previous_response_id` 或完整历史。Chat 则追加带 `tool_calls` 的 assistant 消息及对应的 `role=tool` 消息。

**范围**：增量来自官网对话本身，不切分成品回复。每个 API 请求使用独立网页对话，角色、工具说明及历史都作为文本上下文传递，不具备原生 system 权限。客户端要自行控制敏感内容、授权和工具执行。既往附件不自动重传，续问要再读原文时需重新引用。删除本机文件或响应不影响学校记录。没有内置联网搜索、自由格式自定义工具、图像输入、精确用量或采样控制。中断时请先核对官网记录。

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
