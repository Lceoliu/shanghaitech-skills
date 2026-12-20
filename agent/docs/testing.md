# 测试与校验

## 离线检查（日常提交前跑）

在仓库根目录执行，不需要任何真实账号或联网：

```powershell
# 1. 校验 7 个必需文档、agent/README.md 和清单里的全部 21 个 Skill 结构
python agent/scripts/validate_skill_layout.py

# 2. 仅跑 skd-login 登录核心测试
pytest -q -m "not integration and not extras"

# 3. 跑核心、组件、skd-epan 和 GenAI 的离线模拟测试（GenAI 需安装 .[genai]）
pytest -q -m "not integration"

# 4. 跑浏览器提交流程的 Node.js 离线测试
node --test tests/test_assignment_browser.cjs
```

测试夹具必须全部使用合成数据。绝对不要把真实账号输出、截图、个人记录、Cookie 或密码放进测试文件或日志里。

写测试或做改动时，顺手核对三件事：

- `platforms.json` 里的每条平台路由，是否都能对上对应的 `SKILL.md` 和鉴权方式。
- 跨站会话隔离是否正常（不能串用其他平台的 Cookie）。
- 缺凭据或会话过期时，是否给出清晰提示而不是静默回退到明文或错用其他账号。

## 公开接口冒烟（可选）

仅在需要确认公开页面是否可达时跑，不带任何账号和 Cookie。公开页能打开只说明网络通了，不代表需要登录的接口也能用。

## 实网只读冒烟（需明确授权）

只有在用户明确同意、并已配好对应平台测试账号时，才选跑对应的 `integration` 用例：

```powershell
SKD_USERNAME=2023xxxxxx SKD_PASSWORD=your_password pytest -q -m integration
```

规则：

- 只跑相关的只读检查（登录 + 基础导航），不要一口气跑完整套实网用例。
- 复用已有会话，按 [安全与凭据规则](security.md) 控制登录次数。
- 遇到验证码、二次验证或拒绝访问提示就停下来，不要绕过，也不要擅自打开私人记录或改动学校状态（提交、选课、成绩、作业等）。

汇报结果时，把「离线检查」「公开页可达」「实网只读冒烟」分开写；没跑的项标清楚 `not run`，不要当成已通过。
