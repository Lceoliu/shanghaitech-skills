---
name: skd-assignment-submit
description: 提交本人已经做好的 Blackboard 附件、Gradescope PDF 或代码、Hydro 源码，核对新回执。按原课程作业和文件审阅，不用于开始限时考试、代答题、批量或重复提交。
---

# 提交作业并核对回执

用 `scripts/submission.py`；不使用课件下载、DDL 或只读命令来推断已交。

1. 在已有登录态中找到本人目标作业，确认课程名、作业名和正式地址。页面如果要开始限时尝试、加入竞赛或新建组，不走本流程。Blackboard 用上传作业页；Gradescope 用课程下的作业页；Hydro 用所配置 HTTPS 域的题目页，保留作业 `tid`，确认站点语言 ID。
2. 本地准备。展示课程、题目、文件名、是否会替换之前的提交；PDF 题页关系也要核对。准备只读文件，不上传；计划放用户的私有输出目录。
3. 用户明确确认后，对 Blackboard/Gradescope 或选择浏览器执行的 Hydro，先在目标页执行 `start`，再按[浏览器操作](references/browser.md)上传。对于兼容且已配置的 Hydro，可改用 `hydro-send`，两条路径不能混用。
4. 用当前页面的新编号或新提交详情核对 `receipt`。无回执只报告未确认，到提交历史只读核对；不自动重发。

```text
python submission.py prepare gradescope --kind pdf --url ASSIGNMENT_URL --course COURSE --assignment TITLE --file ANSWERS.pdf --out PRIVATE.json
python submission.py preview PRIVATE.json
python submission.py start PRIVATE.json --current-url ASSIGNMENT_URL --previous none --confirm
python submission.py receipt PRIVATE.json --current-url ASSIGNMENT_URL --page-url RECEIPT_URL --submitted
```

Blackboard 用 `--kind files`，Gradescope 编程用 `--kind code`。重复 `--file` 可交多个附件或代码文件；Gradescope PDF 只收一个。Hydro 额外提供 `--site HTTPS_SITE_OR_DOMAIN --language SITE_LANGUAGE_ID`，只接一个 UTF-8 源码；也可用 `hydro-send PRIVATE.json --profile PROFILE --previous OLD_ID --confirm`。有历史时传实际上一条编号或时间，不填 `none`。回执命令中的 `--submitted` 只用于网站确实显示本次成功的情况。
