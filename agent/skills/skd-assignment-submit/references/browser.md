# 各平台的普通提交页面

沿用当前官方页面和已授权的浏览器。使用当前主机的 Computer Use；先读该浏览器的文件上传文档。以可见控件为准，不能去猜接口、切换身份、忽略证书或启动计时尝试。

把 [browser.js](browser.js) 中两个函数加载到同一个 CUA 会话，令 `flow = assignmentBrowser(tab, start的JSON)`。以下函数接收刚看到的精确角色和名称；先读最新页面后再调用：

- `flow.chooseFiles(role, name, language)` 用官方文件选择器加载审阅过的文件。若站点只支持一次选一个文件，用官方的逐个添加附件流程，执行前复核全套文件，不重试已上传的附件。
- `flow.send(role, name)` 核对页面确实列出所有文件后，点击一次明确的上传/提交按钮。
- `flow.submitMappedPDF(role, name, true)` 仅在确实出现题目／页码分配、且用户已确认所见映射时调用。
- 每次操作后获取新 DOM/AX。若版本控件无法匹配、站点突然要求额外授权或状态不明确，停在该步，用官网继续核对，不重跑 `start`。

## Blackboard Original

在上传作业页确认课程、内容 ID 和可提交状态。经确认选择「浏览我的电脑」或官方对应控件，核对附件清单，点「提交」，不点「保存草稿」。复查提交历史的本次成功提示及确认编号；没有确认编号的旧版本，仅在明显出现与本次文件对应的新尝试/时间时，将该唯一标识给 `receipt --reference`。页面此前已有尝试时，先记录其标识，另行确认是再次提交。

[学校学生手册](https://it.shanghaitech.edu.cn/_upload/article/files/ab/30/aeba684b4894acfaad3ad242c74e/6ff56c10-0663-40e3-a057-ab448133318b.pdf) · [平台提交说明](https://help.anthology.com/blackboard/student/en/original-course-view/assignments/submit-assignments.html)

## Gradescope

作业页确认类型与旧提交。PDF 走 Submit PDF → Select PDF → Upload PDF，代码走作业的文件上传 → Upload。上传可能立即成为正式提交，也可能先让你分配题目和 PDF 页码；文件从上传开始可能对教师可见。题页必须按用户给出的对应关系填写，不用自动顺序猜测。映射完成后点 Submit，查看属于同一课程/作业的新 submission ID。不要把正在运行的自动评分当成失败，不以自动评分判定是否送达。

[PDF 提交](https://guides.gradescope.com/hc/en-us/articles/21864315441677-Submitting-a-PDF-for-an-assignment) · [代码提交](https://guides.gradescope.com/hc/en-us/articles/21865616724749-Submitting-a-Code-assignment)

## Hydro

沿用该题实际显示的站点/域/作业上下文和正式提交链接。选择已确认语言，选文件后点击 Submit，不点 Pretest，不加入竞赛。若正常页面使用编辑器而非文件选择器，可填入经审阅的同一份源码，核对后走正常页面提交。核对新 record ID；判题结果（AC/WA 等）和收到提交是两件事。隐藏记录的作业应留为未确认，不能推断成功后自动补交。

兼容的普通 Hydro 源码题可走 CLI：使用现有 HTTPS 档案，检查本人登录、题号、语言和作业上下文，正式 POST 一次。预检不匹配时没有发送，可转官方浏览器；发送后无明确回执只查历史。

[Hydro 官方提交页模板](https://github.com/hydro-dev/Hydro/blob/master/packages/ui-default/templates/problem_submit.html) · [Hydro 官方处理逻辑](https://github.com/hydro-dev/Hydro/blob/master/packages/hydrooj/src/handler/problem.ts)
