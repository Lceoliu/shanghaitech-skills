"""Open the official OA entry or look up a name in a chosen authorized CSV."""

import argparse
import csv
import json
from pathlib import Path

OA_URL = "https://oa.shanghaitech.edu.cn/wui/main.jsp"
OA_GUIDE = "https://it.shanghaitech.edu.cn/xtbgxt/"
FIELDS = {
    "name": ("姓名", "name"),
    "department": ("部门", "院系", "所属部门", "单位", "department"),
    "title": ("职务", "岗位", "title"),
    "office_email": ("办公邮箱", "office_email"),
    "office_phone": ("办公电话", "office_phone"),
}


def lookup(path: Path, name: str, department: str | None = None) -> dict:
    matches = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        header = {column.strip().casefold(): column for column in reader.fieldnames or ()}
        columns = {
            key: next((header[label] for label in labels if label in header), None)
            for key, labels in FIELDS.items()
        }
        if not columns["name"] or (department and not columns["department"]):
            raise ValueError("The chosen CSV has no name column, or no department column for this filter.")
        for row in reader:
            person = {
                key: row[column].strip()
                for key, column in columns.items() if column and row.get(column)
            }
            if person.get("name", "").casefold() != name.casefold():
                continue
            if department and person.get("department", "").casefold() != department.casefold():
                continue
            matches.append(person)

    result = {"source": "local_csv", "count": len(matches)}
    if len(matches) == 1:
        return dict(result, status="match", contact=matches[0])
    if matches:
        departments = sorted({row["department"] for row in matches if row.get("department")})
        return dict(result, status="ambiguous", departments=departments)
    return dict(result, status="not_found")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("entry", help="Print the official IDS browser entry, without logging in")
    search = actions.add_parser("lookup", help="Search one explicitly selected UTF-8 CSV")
    search.add_argument("csv", type=Path)
    search.add_argument("--name", required=True)
    search.add_argument("--department")
    args = parser.parse_args()
    if args.action == "entry":
        result = {"url": OA_URL, "guide": OA_GUIDE, "auth": "ids_browser", "directory": "通讯录"}
    else:
        name = args.name.strip()
        if not name:
            parser.error("--name must be an exact, nonempty name")
        try:
            result = lookup(args.csv, name, args.department.strip() if args.department else None)
        except (OSError, ValueError, csv.Error) as error:
            parser.exit(1, f"Could not read the chosen directory CSV: {error}\n")
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
