"""Optional ShanghaiTech campus components for ``skd-login``.

Install this package only when an application or agent needs campus-service
interfaces beyond authentication.  The base ``skd-login`` package remains a
small CAS/EAMS login client.
"""

from __future__ import annotations

__all__ = [
    "blackboard",
    "course",
    "curriculum",
    "deadlines",
    "ecourse",
    "gradescope",
    "holiday_registration",
    "legacy_egate",
    "portal",
    "student_profile",
]
