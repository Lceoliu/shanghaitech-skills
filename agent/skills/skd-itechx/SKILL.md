---
name: skd-itechx
description: 在上科大 iTechX 按课程号或课程名找公开课程页、课件、讲义和复习资料。Use for ShanghaiTech iTechX public course and lecture-material lookup, not for personal assignments, grades, or submissions in eCourse, Blackboard, Piazza, or Gradescope.
---

# iTechX 公开课程资料

用技能目录下的 `scripts/search_itechx.py` 检索 iTechX 主站（Python 3.10+，无第三方依赖、不需要登录或令牌）：

```bash
python -X utf8 scripts/search_itechx.py CS100
python -X utf8 scripts/search_itechx.py "Introduction to Programming"
python -X utf8 scripts/search_itechx.py CS100 --include-exams --all-semesters --limit 10
```

- 优先用课程号；按名称时匹配平台发布的原名（不少课程只有英文名）。`ambiguous` 时列出候选课程号和链接，请用户选定后再取资料。
- 可选参数：`--limit`（1–10，默认 `5`）；`--include-exams` 包含往年试卷（分类标为 `试卷` 并排在最前，**仍然排除答案/解析文件**）；`--all-semesters` 跨所有已发布学期检索（输出 `term: "all"` 并在每条资源里附带学期标签）。
- 用 Markdown 返回课程名、课程号、`course_url` 课程页，以及 `term` 标记的学期和少量 `resources` 链接。默认只选最新有符合范围资料的学期；没有筛选到资料时仍提供课程页，别说这门课没有公开资料。
- `not_found` 表示在当前 iTechX 主站索引未查到，不代表上科大没开过这门课。非零退出表示索引、网络或数据读取失败；报告错误，不要把旧版 `/dashboard` 当成当前索引。

数据来自 [iTechX `file-base` 分支](https://github.com/i-TechX/iTechX/tree/file-base/courses)，与主站相同。只链接公开课件、大纲、讲义与复习文档，不下载课程文件，不转发视频，不获取个人课程记录，不发帖、上传或提交。
