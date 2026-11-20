"""Read courses and assignments for the locally configured Gradescope account."""

import argparse
import json
import os
from dataclasses import asdict

from skd_login.accounts import AccountError, get_account, is_configured
from skd_login_components.gradescope import GradescopeClient


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", help="Locally configured Gradescope profile")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("courses", help="List the current student's courses")
    assignments = sub.add_parser("assignments", help="Read assignments for one enrolled course")
    assignments.add_argument("course_id", type=int)
    args = parser.parse_args()

    username = os.environ.get("GRADESCOPE_USERNAME")
    password = os.environ.get("GRADESCOPE_PASSWORD")
    try:
        if args.profile or is_configured("gradescope"):
            account = get_account("gradescope", args.profile or "default")
            username, password = account.username, account.password
    except AccountError as error:
        parser.exit(1, f"{error}\n")
    if not username or not password:
        parser.error("configure the Gradescope account in a local terminal first")

    client = GradescopeClient(auto_login=False)
    try:
        if not client.login(username, password):
            parser.exit(1, "Gradescope rejected this login. Check the local account binding.\n")
        all_courses = client.list_courses()
        if args.command == "courses":
            result = [dict(asdict(course), url=course.get_url()) for course in all_courses]
        else:
            course = next((item for item in all_courses if item.course_id == args.course_id), None)
            if course is None:
                parser.exit(1, "This course is not in the current account's course list.\n")
            result = [asdict(item) for item in client.list_assignments(course)]
    finally:
        client.session.close()
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
