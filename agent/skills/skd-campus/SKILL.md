---
name: skd-campus
description: Route ShanghaiTech (上科大、上海科技大学) campus platform requests, including 校园消息中心、教师库、课程知识库、Blackboard/BB, Piazza, E云课堂/ecourse, 课程回放/ELRC, EPAN/网盘, GenAI/文本对话, 校邮、收发邮件, egate-new、形策、请假、预约, EAMS、成绩单、评教, CourseBench, Gradescope, SI100B Studio/EmotionBench, OJ/Hydro, OpenSIST, OA 通讯录, and iTechX. Use this entry when the platform or cross-platform scope is unclear; do not use it for generic web browsing or to improvise unsupported integrations.
---

# 上科大校园平台入口

1. 从用户的请求确定平台、课程和动作。只有现成平台能满足时直接使用其 Skill；遇到别名、入口更名、不确定是否已打包时运行：

   ```text
   python -X utf8 <本 Skill 目录>/scripts/route.py --platform "上科大 Blackboard"
   python -X utf8 <本 Skill 目录>/scripts/route.py --list
   ```

2. 返回 `packaged` 时使用 `skill` 对应的已安装 Skill，只调用它声明的操作；没有安装它就说明缺少什么。返回 `planned` 或 `unsupported` 时说明当前覆盖缺口，不猜 URL、不去别的平台试账户，也不临时重写脚本。路由命令本身不访问网络。
3. 统一消息、增量推送、校邮全文搜索、课程知识库和教师查询走 `skd-campus-center`。同一门课综合 **EAMS** / **Blackboard** 时可用 `skd-course-hub`。 跨平台 DDL、作业总览或导出 ICS 用 `skd-deadlines`，有既有账号时直接 `--refresh`。形策、学生活动、请假和预约走 `skd-egate`；学期成绩、正式成绩单和评教任务走 `skd-academic-overview`。对“全部平台都查一下”这样的请求，把检查过、失败和未接入的平台分别列出，不能把局部结果称为全部。
4. 日常只需配好两套核心账密（`python -m skd_login.accounts setup`）：IDS 统一认证覆盖 EAMS、Blackboard、E 云课堂、课程回放（ELRC）、EPAN 网盘、GenAI、eGate 和 OA；校邮单独绑定。CourseBench 和 iTechX 免登录；Piazza、Gradescope、Hydro 和 OpenSIST 属于外部/独立课程站，用到时再单独配置或走浏览器会话。已配置档案自动复用，不再次问密码；不要让用户在聊天里发送密码、验证码或 Cookie。未授权或登录失效就引导在本地完成相应平台的授权。
5. 指定使用上科大 GenAI 提问、连续追问或查看可用模型时，用 `skd-genai`。查询模型不发消息；发消息前核实授权范围和数据出校提示，不转发无关上下文。
6. SI100B 表情分类实验、训练日志和 ONNX 兼容性测试走 `skd-si100b-studio`，只用课程站签发的学生临时令牌。正式评测由学生在网页提交。查询 SI100B 的课表、作业或 DDL 仍走相应教学平台。
7. 作业提交或回执用路由器的 `--action submit` 或 `--action receipt`。Blackboard、Gradescope、Hydro 走 `skd-assignment-submit`，E 云课堂走自己的提交步骤。先查再动。远端提交、上传、发信或开始有次数限制的测验，不属于路由器职责；只有目标平台 Skill 明确支持、课程规则允许且用户确认具体动作时才执行。
