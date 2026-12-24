# <img src="docs/media/shanghaitech-skills.svg" width="40" height="40" align="center" alt=""> 上科大 Skills（`shanghaitech-skills`）

## 一站式解决你的所有需求

把上海科技大学常见的校园平台、课程回放、GenAI 对话、EPAN 网盘和邮件收发统一为提供给 AI Agent 用的 23 个 Skills。当别人还在打开各个网页寻找信息的时候，你只需要给自己的 AI Agent 工具提出要求并坐等任务完成。

[安装 Skills](agent/README.md#安装) · [配置账号](agent/docs/install.md#首次配置账号) · [EPAN 手册](agent/docs/epan-guide.md) · [平台清单](agent/skills/skd-campus/references/platforms.json) · [架构说明](agent/docs/architecture.md)

## 这些 Skills 可以用来做什么

以下对话使用示例数据。

### 1. 最近有哪些 DDL？

> **我：** 看一下我最近有哪些 DDL，按截止时间排一下。

**Agent：** 这周有 3 项。最早的是今晚 22:00 截止的普化实验报告。

| 课程 | 来源 | DDL |
| --- | --- | --- |
| 普通化学 I · 实验报告 | E 云课堂 | 12 月 16 日 22:00 |
| 线性代数 · HW3 | Gradescope | 12 月 17 日 23:59 |
| 程序设计 · Lab 8 | Blackboard | 12 月 18 日 18:00 |

### 2. 把写好的作业交上去，确认提交成功

> **我：** 帮我把写好的 `HW3.pdf` 交到 Gradescope 的线性代数 HW3，交完看一下有没有成功。

**Agent：** 线性代数 HW3 还没有提交记录。`HW3.pdf` 共 4 页：第 1 题在第 1 页，第 2 题在第 2–3 页，第 3 题在第 4 页。按这个对应关系提交吗？

> **我：** 确认提交。

**Agent：** 已提交。我重新打开了提交记录，最新回执是 **12 月 16 日 20:42**，文件名和三道题的页码都对得上。

### 3. 有新 Quiz 再提醒我

> **我：** 每周一早上 8 点帮我看看 E 云课堂的普化有没有新 Quiz，有就提醒我。

**Agent：** 已设好定时任务，每周一 08:00（北京时间）检查。现在已有的 3 个 Quiz 已记下，以后只提醒新增的，同一个 Quiz 只提醒一次。

**下周一 08:00 · Agent：** 普通化学 I 发布了 **Quiz 4：化学平衡**，周三 22:00 截止。

### 从一封普化邮件开始

[![播放上科大 Skills 演示：从校邮查到普化分组公告](docs/media/demo.png)](docs/media/shanghaitech-skills.mp4)

[▶ 观看演示（1 分 47 秒，1080p）](docs/media/shanghaitech-skills.mp4) · 网页界面中的个人信息和课程内容已替换为示例数据。

### 4. SI100B 的模型真的进步了吗？

> **我：** 比较我们组最近两次 FER2013 训练。先别跑新实验。

**Agent：** 最佳验证 Macro-F1 从第 19 轮的 0.54 提升到第 23 轮的 0.57，增加了 **3 个百分点**。这是验证集结果，不是排行榜成绩。没有启动新任务。

[只安装 SI100B Skill](agent/skills/skd-si100b-studio/references/usage.md#首次连接) · [接入自己的训练代码](agent/skills/skd-si100b-studio/references/training-contract.md) · [CKPT 转 ONNX](agent/skills/skd-si100b-studio/references/onnx-submission.md) · [查看课程平台源码](https://github.com/Lceoliu/SI100B_EmotionBench)

## 快速上手（懒人版）

复制下面这段话发给你的 Agent 就行。

```text
请帮我安装上科大 Skills（shanghaitech-skills），仓库地址是 https://github.com/Lceoliu/shanghaitech-skills
直接阅读仓库根目录的 AgentInstall.md，按说明安装。安装后告诉我怎么开始用。
```

<details>
<summary><strong>快速上手（古法手作）</strong></summary>
<p>准备好 Python 3.10 或更高版本，在仓库根目录执行：</p>
<pre><code class="language-powershell"># 1. 安装登录、系统凭据库、校园服务、消息中心、GenAI 和 EPAN 的依赖
python -m pip install -e ".[accounts,genai]" -e "./packages/skd-login-components[full]" -e ./packages/skd-epan
&#10;# 2. 在自己的终端里配置账号，密码存入系统凭据库
python -m skd_login.accounts setup
&#10;# 3. 查看配置状态，不显示密码
python -m skd_login.accounts status</code></pre>
<p><strong>把 Skills 装进 Agent</strong></p>
<p>下面两种方式任选一种。以 Codex 为例：</p>
<pre><code class="language-powershell"># 方式一：用 Skills CLI 安装（需要 Node.js / npm）
npx --yes skills add ./agent/skills --agent codex --skill "*" --yes
&#10;# 方式二：用仓库自带脚本安装（支持 codex / claude / cursor / antigravity）
python agent/scripts/install_skills.py --target codex</code></pre>
<p><strong>配哪些账号？</strong></p>
<p>日常使用主要涉及两套账号，按需配置：</p>
<ul>
<li><strong>IDS 学号和密码</strong>（<code>ids/default</code>）：教务、Blackboard、E 云课堂、ELRC、EPAN、GenAI 和 eGate 共用 IDS。OA 通讯录直接用浏览器里的 IDS 登录状态。</li>
<li><strong>校邮</strong>（<code>campus-mail/default</code>）：已有 <code>edge-email</code> 的可以直接绑定，否则使用 IMAP 专用密码。只有网页登录密码时，可用 <code>python agent/skills/skd-campus-mail/scripts/campus_mail.py setup-imap</code> 辅助生成专用密码；验证码和短信验证由你在浏览器完成。</li>
</ul>
<p>其他平台用到再配：</p>
<ul>
<li><strong>CourseBench、iTechX</strong> 的公开资料免登录。</li>
<li><strong>Piazza、Gradescope、Hydro OJ</strong> 按课程单独配置。<strong>OpenSIST</strong> 读取你指定的本地快照。</li>
</ul>
<p>具体步骤见<a href="agent/docs/install.md#首次配置账号">首次配置账号</a>。安装本身不会启动后台任务，定时提醒由支持定时任务的 Agent 或系统调度。</p>
</details>

## 完整功能总表

**16 个平台 + 5 个通用入口 + 2 个底层开发 Skill，共 23 个 Skills。** 各项功能对应的 Skill、使用条件和限制见[功能详表](agent/docs/features.md)。

| 平台 | 内容 | 是否支持 |
| --- | --- | :---: |
| 跨平台消息中心 | 汇总校邮、BB、E 云课堂、Piazza、Gradescope，定时检查，只推送变化 | ✅ |
| 跨平台作业 | 合并 DDL、导出日历；确认后交作业、核对回执 | ✅ |
| 课程速查 | 按课号查课表、考试、课件、评价和往年试卷 | ✅ |
| 校园知识库 | 搜邮件、课件和回放转写，定位到原文 | ✅ |
| 教师查询 | 按姓名、院所或研究方向查六个院所的公开教师信息 | ✅ |
| EAMS 教务 | 查课表、考试、培养方案、成绩、GPA 和评教待办 | ✅ |
| E 云课堂 | 查公告、课件、作业、师生名单，提醒新 Quiz | ✅ |
| Blackboard（BB） | 查课程内容、作业要求和截止时间，下载附件 | ✅ |
| ELRC 课程回放 | 找某节课、截取音视频、查看或生成转写 | ✅ |
| Piazza | 搜索课程公告、讨论帖和师生回复 | ✅ |
| Gradescope | 查作业状态、提交 PDF 或代码、核对题目页码 | ✅ |
| [SI100B Studio](agent/skills/skd-si100b-studio/SKILL.md) | 比较小组实验、查日志和报告，确认后启动训练或 ONNX 兼容性测试 | ✅ |
| Hydro OJ | 查题单、进度和截止时间，提交源码 | ✅ |
| 上科大校邮 | 搜邮件、看正文；绑定 `edge-email` 后可下载附件、回复和发信 | ✅ |
| EPAN 网盘 | 搜文件、批量上传下载、同步、恢复历史版本、Windows 挂盘 | ✅ |
| eGate 服务大厅 | 查形策次数和办件进度，确认后预约讨论室、请假、登记离返校 | ✅ |
| OA 通讯录 | 按姓名或部门查办公联系方式 | ✅ |
| GenAI | 多轮对话、上传文件、流式输出、工具调用，接入 Codex | ✅ |
| CourseBench | 查课程、任课教师、评分和评价 | ✅ |
| iTechX | 找往期课件、复习资料和往年试卷 | ✅ |
| OpenSIST | 从本地快照查留学项目和匿名统计 | ✅ |

## 文档导航

- [给 Agent 的安装说明](AgentInstall.md)
- [Agent Pack 入口与安装](agent/README.md)
- [安装与首次配置账号](agent/docs/install.md)
- [EPAN 网盘与挂盘实用手册](agent/docs/epan-guide.md)
- [仓库架构与依赖方向](agent/docs/architecture.md)
- [安全与凭据规则](agent/docs/security.md)
- [API 接口约定](agent/docs/api-contracts.md)
- [核心登录模块 `skd-login`](agent/docs/core-login.md)
- [服务组件与 `skd-epan` 客户端](agent/docs/components.md)
- [离线检查与实网冒烟测试](agent/docs/testing.md)
- [`skd-epan` 子包说明](packages/skd-epan/README.md)

## 许可

MIT License（见 [LICENSE](LICENSE)）。
