# Core Login

Use `skd-login` when the task only needs campus authentication.

```python
from skd_login.core import SKDLoginClient

client = SKDLoginClient(
    credential_path="user.secret",
    session_state_path="skd_session.json",
)

client.restore_or_login()
client.save_session_state()
```

Useful methods:

- `login()`
- `restore_or_login()`
- `validate_session()`
- `ensure_logged_in()`
- `get_student_info()`
- `load_credentials_from_file()`
- `load_credentials_from_env()`
- `load_session_state()`
- `save_session_state()`
- `close()`

Agent rule: do not repeatedly login. Reuse session state and validate before
forcing relogin.
