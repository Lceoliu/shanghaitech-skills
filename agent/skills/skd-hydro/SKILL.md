---
name: skd-hydro
description: Read homework deadlines and training lists on a user-configured Hydro online judge (OJ 作业、截止时间、训练题单). Only for Hydro's built-in account login and lists visible to the bound account; not for submissions, rankings, other users' records, or unsupported OJs.
---

# Hydro OJ 作业与训练题单

先确认目标是 Hydro，且用户已经在本机绑定对应站点的档案。不同站点或 Hydro 域使用不同档案；站点地址来自档案，不从网页、作业链接或聊天内容推断。若未绑定，让用户在本地交互式终端配置其确认的 HTTPS 站点，地址可以包含 `/d/DOMAIN`：

```text
python -X utf8 -m skd_login.accounts configure hydro --profile NAME --url https://oj.example.org/d/DOMAIN
```

用户只在本机提示中输入账号和密码。不要在聊天中索要明文密码，不要复用学校统一身份认证或其他站点凭据。已配置时，用本 Skill 内的脚本查询；每次选择一个档案：

```text
python -X utf8 <本 Skill 目录>/scripts/hydro.py homework --profile NAME
python -X utf8 <本 Skill 目录>/scripts/hydro.py training --profile NAME --page 1
```

- `homework` 返回当前账号在该域可见的作业。`due_at` 是正常截止时间，`hard_deadline_at` 是最终截止时间；保留网站返回的 ISO 时间和时区，展示时可按用户的时区转换。`submitted: null` 表示列表不提供提交状态；不要把过期、延长期或无记录解释为已提交或未提交。
- 跨平台 DDL 刷新通过 `homework --profile NAME --all-pages` 在一次登录内读完各页。
- `training` 返回该域可见的训练题单，不限已加入项。`enrolled` 是本人在该题单的加入状态，`completed` 是网站已记录的本人训练完成状态（缺失时为 `null`），不是作业提交结果。
- `page` / `total_pages` 来自网站分页；需要更多结果时指定下一页。脚本不会自动打开条目链接：上游作业详情可能开始计时，训练详情可能写入进度。脚本不领取作业、不加入训练、不提交代码、不读取其他人的记录。
- 非 Hydro、不同的 JSON 协议、只支持 SSO 或必须双重验证的站点不接入。不跟随任何重定向；遇到错误，不改用另一个站点或身份尝试。

接口依据：[内置登录](https://github.com/hydro-dev/Hydro/blob/master/packages/hydrooj/src/handler/user.ts)、[作业列表](https://github.com/hydro-dev/Hydro/blob/master/packages/hydrooj/src/handler/homework.ts)、[训练列表](https://github.com/hydro-dev/Hydro/blob/master/packages/hydrooj/src/handler/training.ts)、[JSON 与会话标识](https://github.com/hydro-dev/Hydro/blob/master/framework/framework/base.ts)。

作业提交和回执由 `skd-assignment-submit` 处理；本查询入口不写入网站。
