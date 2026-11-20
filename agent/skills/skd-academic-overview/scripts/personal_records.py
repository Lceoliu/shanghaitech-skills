"""Read own EAMS grade records and evaluation tasks, or resolve the official transcript workflow."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sys

import requests

from skd_login import SKDLoginClient
from skd_login_components.personal_records import (
    EvaluationBrowserRequired, evaluation_workflow, fetch_evaluation_tasks, fetch_grade_history,
    parse_evaluation_tasks, parse_grade_history, transcript_workflow,
)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--credential-path", type=Path, help="existing private IDS configuration (optional)")
    p.add_argument("--session-state", type=Path, help="reuse an existing IDS session file (optional)")
    sub = p.add_subparsers(dest="command", required=True)
    grades = sub.add_parser("grades", help="list grades and the school's semester GPA")
    grades.add_argument("--academic-year")
    grades.add_argument("--term")
    grades.add_argument("--from-html", type=Path, help="parse an already saved official grades page")
    evaluation = sub.add_parser("evaluation", help="read midterm/final evaluation tasks")
    evaluation.add_argument("--browser", action="store_true", help="show the official interactive workflow")
    evaluation.add_argument("--only-pending", action="store_true")
    evaluation.add_argument("--midterm-json", type=Path)
    evaluation.add_argument("--final-json", type=Path)
    transcript = sub.add_parser("transcript", help="show the official signed transcript workflow")
    transcript.add_argument("--language", choices=("zh", "en"), default="zh")
    transcript.add_argument("--alumni", action="store_true")
    args = p.parse_args(argv)
    if args.command == "grades" and args.academic_year and not re.fullmatch(r"\d{4}-\d{4}", args.academic_year):
        p.error("use YYYY-YYYY for --academic-year")
    if args.command == "evaluation" and bool(args.midterm_json) != bool(args.final_json):
        p.error("provide both evaluation snapshot files")
    try:
        if args.command == "transcript":
            result = transcript_workflow(args.language, args.alumni)
        elif args.command == "evaluation" and args.browser:
            result = evaluation_workflow()
        elif args.command == "grades" and args.from_html:
            result = parse_grade_history(args.from_html.read_text(encoding="utf-8-sig"), year=args.academic_year, term=args.term)
        elif args.command == "evaluation" and args.midterm_json:
            result = {kind: parse_evaluation_tasks(json.loads(file.read_text(encoding="utf-8-sig")), kind)
                      for kind, file in (("midterm", args.midterm_json), ("final", args.final_json))}
        else:
            with closing(SKDLoginClient(credential_path=args.credential_path, session_state_path=args.session_state,
                                        max_retries=1)) as client:
                if not client.restore_or_login():
                    raise RuntimeError("无法建立已有 IDS 会话。")
                if args.command == "grades":
                    result = fetch_grade_history(client, year=args.academic_year, term=args.term)
                else:
                    result = fetch_evaluation_tasks(client)
    except EvaluationBrowserRequired:
        print(json.dumps(evaluation_workflow(), ensure_ascii=False, indent=2))
        return 3
    except (OSError, RuntimeError, ValueError, requests.RequestException) as error:
        print(f"教务查询失败：{type(error).__name__}。", file=sys.stderr)
        return 1
    if args.command == "evaluation" and args.only_pending and "midterm" in result:
        result = {kind: [row for row in rows if row["status"] == "pending"] for kind, rows in result.items()}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
