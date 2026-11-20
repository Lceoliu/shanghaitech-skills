# skd-login-components

Optional ShanghaiTech campus-service components for `skd-login`.

Install this package when an application or agent needs campus features beyond
CAS/EAMS login:

```bash
pip install skd-login-components
```

The base package stays small:

```bash
pip install skd-login
```

Core login:

```python
from skd_login.core import SKDLoginClient
```

Optional components:

```python
from skd_login_components.course import fetch_course_timetable
from skd_login_components.curriculum import fetch_training_plan, fetch_plan_completion
from skd_login_components.blackboard import BlackboardClient
```
