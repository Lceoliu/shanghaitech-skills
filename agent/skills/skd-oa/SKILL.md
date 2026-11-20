---
name: skd-oa
description: 使用上海科技大学 OA（协同管理系统）的授权通讯录，按姓名和部门查询对当前账号可见的办公联系信息；支持校方入口和对用户指定通讯录 CSV 的精确查询。不用于批量枚举、审批、表单或个人敏感资料。
---

# 上科大 OA 通讯录

学校[登录说明](https://it.shanghaitech.edu.cn/xtbgxt/)和[微服务列表](https://it.shanghaitech.edu.cn/2020/1119/c8891a62865/page.htm)确认 OA 使用 IDS，通讯录属「综合办公」。

- **在线时走官方页面**：打开 [OA](https://oa.shanghaitech.edu.cn/wui/main.jsp)；也可以从 Egate 的「业务导航 → 协同管理系统」进入。优先用用户同一个已登录浏览器。若 IDS 会话已失效，由用户在校方页面重新登录，不让用户在聊天发凭据。Python 的本地 IDS 档案不会自动注入浏览器。
- 只用账号实际可见的「通讯录」入口和查询框，按明确姓名查找。有同名先用部门消歧。只返回当前页面可见且用户需要的办公字段（单位、职务、办公邮箱或办公电话，如有）。入口不可见或系统拒绝访问就说明权限边界；不要猜 API、翻其他表或用其他账号补齐。
- **离线时使用用户明确指定的 UTF-8 CSV**：只接受用户已获授权的通讯录表；不自动生成全校通讯录，不假定平台一定提供导出按钮。

```text
python -X utf8 <本 Skill 目录>/scripts/oa_directory.py entry
python -X utf8 <本 Skill 目录>/scripts/oa_directory.py lookup CONTACTS.csv --name 姓名 --department 部门
```

CSV 仅返回精确匹配；同名未消歧时只列部门候选，不输出联系方式。零条表示这份当前数据没有匹配，不代表校内没有此人。此版本不含直接调用 OA 受保护通讯录接口的 CLI。
