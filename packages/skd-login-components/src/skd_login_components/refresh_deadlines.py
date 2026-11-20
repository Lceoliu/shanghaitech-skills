"""Refresh deadlines through the existing campus readers."""

from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys

import requests

from skd_login import SKDLoginClient
from skd_login.accounts import AccountError, get_account, is_configured
from .blackboard import fetch_blackboard_deadlines
from .ecourse import EcourseClient
from .gradescope import GradescopeClient, GradescopeError


LIVE_SOURCES = ("ecourse", "blackboard", "gradescope", "hydro")


def _ready(source, args):
    if source in ("ecourse", "blackboard"):
        profile = os.environ.get("SKD_IDS_PROFILE", "default")
        return bool((source == "ecourse" and args.ecourse_session and args.ecourse_session.is_file())
                    or args.credential_path or (args.session_state and args.session_state.is_file())
                    or is_configured("ids", profile)
                    or (os.environ.get("SKD_USERNAME") and os.environ.get("SKD_PASSWORD")))
    if source == "gradescope":
        return is_configured("gradescope", args.gradescope_profile)
    return is_configured("hydro", args.hydro_profile)


def _hydro(home, profile):
    script = home / "skd-hydro" / "scripts" / "hydro.py"
    result = subprocess.run([sys.executable, "-X", "utf8", str(script), "homework", "--profile", profile, "--all-pages"],
                            capture_output=True, text=True, encoding="utf-8", timeout=150)
    if result.returncode:
        raise RuntimeError(f"Hydro reader exited {result.returncode}")
    return json.loads(result.stdout)


def payloads(args, skills_home: Path):
    """Yield (source, status, JSON-compatible snapshot, error or reason)."""
    with closing(SKDLoginClient(credential_path=args.credential_path, session_state_path=args.session_state,
                                max_retries=1)) as core:
        for source in args.refresh or LIVE_SOURCES:
            try:
                if not _ready(source, args):
                    yield source, "error" if args.refresh else "skipped", None, "account_or_session_not_configured"
                    continue
                if source == "ecourse":
                    with closing(EcourseClient(core, session_state_path=args.ecourse_session)) as ecourse:
                        ecourse.authenticate()
                        value = ecourse.scan(semester=args.ecourse_semester, include_submitted=True)
                elif source == "blackboard":
                    if not core.is_logged_in and not core.restore_or_login():
                        raise RuntimeError("cannot establish IDS session for Blackboard")
                    value = [item.asdict() for item in fetch_blackboard_deadlines(core, ensure_session=False)]
                elif source == "gradescope":
                    credential = get_account("gradescope", args.gradescope_profile)
                    with closing(GradescopeClient(auto_login=False, timeout=core.timeout)) as client:
                        if not client.login(credential.username, credential.password):
                            raise RuntimeError("Gradescope did not confirm login")
                        value = [{"title": assignment.title, "course": course.full_name or course.short_name,
                                  "status": assignment.status, "due_dates": assignment.due_dates,
                                  "url": assignment.get_url()}
                                 for course in client.list_courses()
                                 for assignment in client.list_assignments(course)]
                        for row in value:
                            row["due_dates"] = list(row["due_dates"])
                else:
                    value = _hydro(skills_home, args.hydro_profile)
            except (AccountError, GradescopeError, RuntimeError, ValueError, OSError,
                    requests.RequestException, subprocess.TimeoutExpired) as error:
                yield source, "error", None, type(error).__name__
                continue
            yield source, "ok", value, None
