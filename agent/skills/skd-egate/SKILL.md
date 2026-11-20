---
name: skd-egate
description: 查上科大 eGate 大厅、形策本学期/累计次数、已参加活动，以及本人请假、办件进度、讨论室空位和我的预约。
---

# 上科大 eGate

用本 Skill 的 `scripts/egate.py`。查大厅入口无需登录；形策和旧版活动记录复用本地 IDS；其他个人业务使用已登录的官网页面。

```text
python egate.py --query "学生请假"
python egate.py --lecture-count
python egate.py --attended-activities
python egate.py --workflow activities|leave|cases|room-availability|reservations
```

最后一行从五种查询里选一种。已配置过 IDS 不再问密码；如有既有私有会话文件，可用 `--session-state FILE`。查询次数时照实给出本学期和累计；只有已核对该届要求才用 `--required-total N` 计算差额。活动列表为空与形策次数不是同一结论，需要明细时再看新版 eGate 的学生活动。

`--workflow` 返回对应官网入口和走法；加 `--resolve-card` 可从当前大厅解析对应服务卡片直达链接。用户要查**结果**时，从同一已登录浏览器打开该流程，而不是只给入口。按页面实际显示：
- 学生活动：本人已参加记录、日期与认定状态。
- 学生请假/我的办件：本人申请或已发起事项、当前状态、可见审批节点。
- 讨论室空位：选日期和时段，报告实际可预约的房间和容量；我的预约：读本人预约的房间、时段、状态。

找不到结果时，区分网页明确没有记录、尚未登录和页面加载失败。以上查询不预约、不签到，不新建或撤销办件。公开目录的 `--query` 只过滤单页，不把未命中说成没有该服务。
