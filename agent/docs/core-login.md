# 核心登录模块（`skd-login`）

只需要上科大 CAS/EAMS 登录和会话管理时，使用 `skd-login`。

## 账号配置 CLI（`skd_login.accounts`）

平时用交互式终端跑一次，密码直接存进操作系统凭据库：

```powershell
# 交互引导配置两套核心账密（IDS + 校邮）
python -m skd_login.accounts setup
# 只配 IDS，跳过校邮
python -m skd_login.accounts setup --skip-mail

# 查看已配置的档案状态（不打印密码）
python -m skd_login.accounts status
python -m skd_login.accounts status --json

# 单独配置、检查或删除某个档案（provider 支持 ids / campus-mail / hydro / piazza / gradescope）
python -m skd_login.accounts configure ids
python -m skd_login.accounts configure hydro --profile COURSE --url https://your-hydro.example/d/DOMAIN
python -m skd_login.accounts check ids
python -m skd_login.accounts forget piazza
```

`check` 只检查本地元数据与凭据是否存在，不会联网。多套 IDS 档案可以通过环境变量 `SKD_IDS_PROFILE` 切换。

## `SKDLoginClient` 基本用法

```python
from skd_login.core import SKDLoginClient

client = SKDLoginClient(
    session_state_path="skd_session.json",
)

client.restore_or_login()
print(client.get_student_info())
client.save_session_state()
client.close()
```

凭据解析顺序（从高到低）：

1. 构造函数或 `login()` 显式传入的 `username` / `password`
2. 显式传入的 `credential_path`（支持 INI `[user_info]`、JSON `{"username", "password"}` 或旧式两行文本）
3. 系统凭据库中的 IDS 档案（`SKD_IDS_PROFILE` 或默认 `ids/default`）
4. 环境变量 `SKD_USERNAME` / `SKD_PASSWORD`

常用方法：

- `login(username=None, password=None)`：发起 CAS 登录
- `restore_or_login(username=None, password=None, force_relogin=False)`：优先恢复已有会话，失效再登录
- `validate_session()`：验证当前会话是否仍然有效
- `ensure_logged_in(force_relogin=False)`：确保会话可用，过期则自动重登
- `get_student_info()`：获取学生基本信息（姓名、性别、年级、专业、院系、学号）
- `load_credentials_from_file(path=None)` / `load_credentials_from_env()`：加载凭据
- `load_session_state(path=None)` / `save_session_state(path=None, include_credentials=False)`：读写会话文件
- `close()`：关闭底层 `requests.Session`

需要多线程并发复用时，使用 `from skd_login import ThreadSafeClient`。需要验证码识别回调时，可传 `captcha_solver=default_ddddocr_solver()`（需安装 `.[captcha]`）。

**使用习惯**：不要每次操作都重新登录。优先用 `restore_or_login()` 复用已保存的会话文件。
