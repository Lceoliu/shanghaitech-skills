# 作业与练习：本地准备、人工确认、一次提交

命令均以 `python SCRIPT [--repo-root HOST] --session-state SESSION` 开始；
输出选项 `--output FILE` 放在子命令之前。`SCRIPT` 为本 skill 的脚本绝对路径。

## 作业

1. 读取 `homework`、`activity` 与 `homework-records`，核对个人/分组模式、
   提交次数、截止时间、文件格式，以及已有草稿 ID。
2. 文件上传需用户授权该文件与目标：
   `upload --file FILE --parent-type PARENT_TYPE --parent-id ID --confirm`。
   parent_type 使用实际上传上下文值，不猜；仅在原始上传上下文提供 source 时加
   `--source SOURCE`。返回的 upload ID 才能放进 proposal。
3. 离线生成：`prepare-homework --activity-id ID --comment-file TEXT
   [--upload-id UPLOAD_ID] [--draft] [--submission-id EXISTING_DRAFT_ID]`。
   TEXT 是按课程要求准备的 UTF-8 文本/HTML。已有草稿更新用 PUT；新草稿/最终
   提交用 POST。`--mode multiple` 需 `--multiple-choice-title`，不是分组 ID。
4. 显示 proposal 的目标、comment、uploads、is_draft；得到人类确认后执行
   `submit --proposal PROPOSAL --confirm`。再读个人记录，不只依据 HTTP 200 宣称成功。

分组提交与教师批阅尚无专项验收；不要把教师接口或全班记录当作个人提交能力。

## 练习

1. `quiz --exam-id ID` 不开始答题。核对开放状态、练习身份、限时及次数。
2. 授权开始具体练习后：`--output ATTEMPT begin-quiz --exam-id ID --confirm-start`。
   会 GET distribute 分配试卷；无已有暂存时 POST storage 创建 attempt。
3. 阅读 ATTEMPT 的 paper.subjects、选项 ID 和 submission.id。由 AI 根据题目
   推理，不调用“参考答案”或教师题库接口。生成本地 ANSWERS 与解释文本。
4. `--output PROPOSAL prepare-quiz --attempt ATTEMPT --answers ANSWERS
   --explanation-file EXPLANATION`。这一步完全离线。
5. 展示每道题、选择/文本答案、解释、未作答项目及目标练习，等待用户确认。
   `submit --proposal PROPOSAL --confirm` 最终提交；随后 `quiz` 读回记录。

ANSWERS 为以真实 subject ID 字符串作键的 JSON 对象：

```json
{
  "101": 501,
  "102": [601, 603],
  "103": "简答正文",
  "104": ["填空一", "填空二"]
}
```

- 单选/判断使用 option ID，不使用 A/B/C 的位置；多选为 option ID 数组。
- 简答可用字符串，或 `{ "answer": "正文", "attachments": [] }`。
- 填空 answers 的内容结构须参照该题真实返回结构；普通文本空使用字符串数组。
- 复合题使用子题 ID，编码器会保留 parent_id 并展开子题。
- text 不提交；paragraph_desc 产生空答案。未知题型快速失败，不擅自编造格式。
- 缺失答案会编码为空；预览必须指出缺失，不能用猜测填满以掩盖不确定性。

最终 POST `/api/exams/{id}/submissions`：
`exam_paper_instance_id,exam_submission_id,subjects,progress,reason="user"`。
无最终提交重试、无验证码绕过、无 IP/监考/出勤限制绕过。

上传实现保留站点的普通 multipart PUT、S3/WRPC 字节 PUT+callback、QINIU
分块上传分支；目前仅模拟验证，首次真实使用前确认文件与目标，读回实际附件。
视频转码、SCORM、互动教材导入不属于当前附件上传验收范围。
