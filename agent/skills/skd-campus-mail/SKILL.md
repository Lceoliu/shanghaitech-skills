---
name: skd-campus-mail
description: 读、搜和管理上科大校邮。复用已绑定的 edge-email 搜邮件、下载附件、写草稿、发信、回复、回复全部或转发；没有邮件助手时，可走只读 IMAP 查近期收件箱。
---

# 上科大校邮

Agent 优先用 [统一收件箱](../skd-campus-center/SKILL.md) 的 `center.py mail "关键词" --sender "邮箱或域名" --refresh` 搜正文或 `mail --unread` 查本地新消息；`read ID` 读取已缓存正文。下载附件、查完整历史或写信仍用本脚本，区分本地记录号和原邮件 UID。

用本 Skill 的 `scripts/campus_mail.py`。默认优先使用已配置的 **edge-email**；未配置时用官方只读 IMAP。不因某个后端操作失败而在另一个后端重试。

## 一次配置

- 已有邮件助手：在本机执行 `python campus_mail.py bind-edge "<现有 client.json>"`。只记录指向既有配置的本机路径，不复制令牌或重新绑定校邮。也支持 `EMAIL_HELPER_CLIENT_CONFIG` 或临时 `--edge-config PATH`。若该助手有多个上科大账号，在命令前部用 `--account ADDRESS` 选择。
- 只读 IMAP：`python -m skd_login.accounts configure campus-mail`。在[上科大校邮客户端专用密码手册](https://it.shanghaitech.edu.cn/2025/0619/c13047a1112015/page.htm)所示页面生成 16 位专用密码。需要强制走 IMAP 时，在子命令前加 `--backend imap`；它只访问官方 IMAP/TLS 收件箱，不标已读。
- **辅助生成 IMAP 专用密码（`setup-imap`）**：如果手头先填了校邮网页登录密码，可以在本地终端运行（需已安装 `playwright` 和 Chromium）：

```text
python campus_mail.py setup-imap
python campus_mail.py --profile default setup-imap --web-profile default --label ShanghaiTechSkills --timeout 180
```

  - 参数说明：全局 `--profile`（放在子命令前，默认 `default`）指定要写入 IMAP 专用密码的 `campus-mail` 档案；`--web-profile`（默认 `default`）指定读取网页密码的 `campus-mail-web` 档案（若不存在则回退读取 `campus-mail`）；`--label` 指定专用密码备注名（默认 `ShanghaiTechSkills`）；`--timeout` 指定等待登录和二次验证的秒数（默认 `180`）。
  - 执行流程：脚本会打开可见浏览器并自动填充官方登录页账号密码；**如果弹出短信二次验证（`FA_NEED_VERIFY_CELL`）或验证码，必须由本人在浏览器窗口手动完成，严禁绕过**。登录后脚本会自动尝试打开【设置 -> 安全设置 -> 客户端专用密码 -> 生成专用密码】；若未能自动提取到 16 位专用密码，会提示你在终端隐藏输入（`getpass`）。
  - 校验与保存：先用新密码只读验证 IMAP 登录，通过后原网页密码（若与专用密码不同）会备份到 `campus-mail-web`，新生成的 16 位 IMAP 专用密码写入 `campus-mail`（均存系统凭据库）。成功返回退出码 `0`，验证失败返回 `1` 并保留原档案。

## 查询和附件

```text
python campus_mail.py folders --remote
python campus_mail.py search "考试" --folder INBOX --limit 20
python campus_mail.py search --unread --after 2026-11-01T00:00:00+08:00
python campus_mail.py read MESSAGE_ID --part headers|body|recipients|attachments
python campus_mail.py download MESSAGE_ID ATTACHMENT_INDEX DESTINATION
```

`headers|body|recipients|attachments` 表示四选一。查询的 `next_cursor` 用作下一页的 `--before-id`。助手搜的是已同步归档；`folders --remote` 检查实时 IMAP。邮件助手用搜索返回的 `id`，IMAP 用它自己返回的 `uid`，不能混用。IMAP 只支持按近期主题检索及查看，附件只能列名。收件人只读邮件头可见的 To/Cc，不猜 Bcc。下载使用用户指定的新路径，不执行附件。

## 草稿、发送和管理

```text
python campus_mail.py draft --to ADDRESS --subject SUBJECT --body-file BODY.txt
python campus_mail.py reply MESSAGE_ID --body-file BODY.txt
python campus_mail.py reply-all MESSAGE_ID --body-file BODY.txt
python campus_mail.py forward MESSAGE_ID --to ADDRESS --with-original-attachments
python campus_mail.py drafts
python campus_mail.py edit-draft DRAFT_ID --cc ADDRESS --attach FILE
python campus_mail.py show-draft DRAFT_ID
python campus_mail.py send DRAFT_ID --confirm
python campus_mail.py manage MESSAGE_ID read --confirm
python campus_mail.py manage MESSAGE_ID move --folder FOLDER --confirm
python campus_mail.py manage MESSAGE_ID trash --confirm
```

普通回复保留原邮件线程；回复全部按 Reply-To/From、To/Cc 合并，移除本人地址。转发默认带原信正文，原附件只有明确要求时才用 `--with-original-attachments`。草稿可以用 `discard-draft DRAFT_ID --confirm` 丢弃；`manage` 也支持 read/unread、star/unstar、move、trash、tags，tags 是助手侧标签。

草稿不等于发送。发信前用 `show-draft` 给用户核对 To/Cc/Bcc、主题、正文和附件；确认为这份草稿后才 `send --confirm`。超时或状态不明先查草稿，不重发。移动、丢草稿或改标记也要对应到用户指定的邮件和动作。
