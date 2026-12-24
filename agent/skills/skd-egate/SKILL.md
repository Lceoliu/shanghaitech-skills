---
name: skd-egate
description: 查上科大 eGate 大厅、形策本学期/累计次数、已参加活动，以及本人请假、办件进度、讨论室空位和我的预约；在确认后办理讨论室预约、学生请假、假期离返校登记。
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

## 预约与申请（与上面只读查询分开）

用本目录 `scripts/affairs.py`。电子办事须先向用户核对具体房间、日期、时段、参与人、请假内容或假期登记内容，获得当次确认。**不得代签到、批量抢占、代审批或遇到超时自动重试**。浏览器流程需要本机 Chrome 与 `skd-login-components[browser]`。

将以下任一对象单独保存在本人目录的 `*.request.json` 文件。日期、姓名、事由、下拉选项等均须按真实请求和网页调整，不能将示例直接提交。

```json
{"action":"room","room":"讨论室201","date":"2030-01-08","start":"14:00","end":"15:00","type":"官网预约类型","topic":"官网预约主题","participants":["参与者甲","参与者乙"]}
```
```json
{"action":"leave","type":"事假","start":"2030-01-08 09:00","end":"2030-01-08 12:00","reason":"真实事由","contact":"紧急联系人","phone":"联系电话"}
```
```json
{"action":"holiday","holiday_code":"开放假期代码","academic_year":"官网学年","leave_type":"stay","phone":"本人电话"}
```

```powershell
python affairs.py holidays
python affairs.py preview item.request.json
python affairs.py fill item.request.json
python affairs.py submit item.request.json --confirm
python affairs.py receipt item.request.json
```

- `preview` 离线检查。对讨论室、学生请假，`fill` 只预填；`submit` 通过公开服务卡片打开 Chrome，用户在官方页面完成登录后，按提示让脚本选房间、日期、下拉选项和人员或填写请假表。上传证明材料及验证码由本人在网页完成。最终核对所填字段并在本地输入 SUBMIT 才会点击提交。按钮或日期无法唯一定位则停止，不猜选项。参见[讨论室指南](https://library.shanghaitech.edu.cn/2024/1114/c4047a1102594/page.htm)和[学生事务说明](https://it.shanghaitech.edu.cn/8619/list.htm)。
- 假期登记先运行 `holidays` 读取开放假期和已登记记录。留校用 stay，离校用 leave，另填 leave_start_date、leave_end_date、expected_return_date、leave_reason_code、destination_address 等官网要求的字段。该流程用 IDS 客户端直接提交，`--confirm` 为最终确认；回查新记录，只有唯一新记录才报 confirmed。
- 点击或发送前在申请文件旁保存 `.receipt.json`。同一文件再次提交将被阻止。浏览器的 confirmed 表示页面明确提示成功，不代表审批通过。`check_required`、网络错误或页面变化时，先从“我的预约”“我的请假”或 `holidays` 查询真实结果。切勿换文件名重试。
