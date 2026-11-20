"""Read OpenSIST project metadata and privacy-limited counts from a local JSON snapshot."""

import argparse
import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

SOURCE = "https://opensist.tech/"
MIN_CONTRIBUTORS = 5


class SnapshotError(ValueError):
    """The input is not a supported OpenSIST snapshot."""


def identifier(value):
    if type(value) is int and value > 0:
        return str(value)
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value):
        return value
    return None


def program_identifier(value):
    # Historical exports use human-readable project IDs; match them verbatim.
    if isinstance(value, str) and 0 < len(value) <= 128 and value == value.strip() and value.isprintable():
        return value
    return identifier(value)


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def load_snapshot(path):
    try:
        with path.open(encoding="utf-8-sig") as f:
            snapshot = json.load(f)
    except (UnicodeError, ValueError) as exc:
        raise SnapshotError("snapshot must be UTF-8 OpenSIST dataset JSON") from exc

    if not isinstance(snapshot, dict) or snapshot.get("source") not in (SOURCE, SOURCE.rstrip("/")):
        raise SnapshotError("expected an OpenSIST dataset object from https://opensist.tech/")
    snapshot_date = snapshot.get("snapshot_date")
    if not isinstance(snapshot_date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", snapshot_date):
        raise SnapshotError("snapshot_date must be YYYY-MM-DD in the snapshot metadata")
    try:
        date.fromisoformat(snapshot_date)
    except ValueError as exc:
        raise SnapshotError("snapshot_date is not a valid calendar date") from exc
    if snapshot.get("timezone") != "Asia/Shanghai":
        raise SnapshotError("snapshot timezone must be Asia/Shanghai")
    if not isinstance(snapshot.get("programs"), list):
        raise SnapshotError("snapshot must include a programs list")

    programs = {}
    for row in snapshot["programs"]:
        if not isinstance(row, dict):
            raise SnapshotError("invalid project record in programs")
        program_id = program_identifier(row.get("ProgramID"))
        if program_id is None or program_id in programs:
            raise SnapshotError("missing, invalid or duplicate ProgramID in programs")
        program = {"program_id": program_id}
        for source, output in (("University", "university"), ("Program", "program"),
                               ("Degree", "degree")):
            value = row.get(source)
            if isinstance(value, str) and value.strip():
                program[output] = value.strip()
            elif source in ("University", "Program"):
                raise SnapshotError("project records must contain University and Program")
            else:
                program[output] = None
        regions = row.get("Region")
        if isinstance(regions, str):
            regions = [regions]
        program["regions"] = (
            [region.strip() for region in regions if isinstance(region, str) and region.strip()]
            if isinstance(regions, list) else []
        )
        programs[program_id] = program

    metadata = {"source": SOURCE, "snapshot_date": snapshot_date, "timezone": "Asia/Shanghai"}
    return snapshot, metadata, programs


def search_programs(programs, query, limit):
    needle = normalized(query)
    scored = []
    for program_id, program in programs.items():
        university = normalized(program["university"])
        name = normalized(program["program"])
        degree = normalized(program["degree"] or "")
        regions = tuple(map(normalized, program["regions"]))
        if query == program_id:
            rank = 0
        elif needle in (university, name, f"{university} {name}"):
            rank = 1
        elif all(any(term in field for field in (university, name, degree, *regions))
                 for term in needle.split()):
            rank = 2
        else:
            continue
        scored.append((rank, university, name, program_id, program))
    scored.sort()
    return [program for *_, program in scored[:limit]], len(scored)


def summarize(snapshot, program_id):
    if "applications" not in snapshot:
        return {"status": "unavailable"}
    rows = snapshot["applications"]
    if not isinstance(rows, list):
        raise SnapshotError("snapshot applications must be a list")
    contributors = set()
    record_count = 0
    for row in rows:
        row_program_id = program_identifier(row.get("ProgramID")) if isinstance(row, dict) else None
        if row_program_id is None:
            raise SnapshotError("expected valid ProgramID values in applications")
        if row_program_id != program_id:
            continue
        applicant_id = identifier(row.get("ApplicantID"))
        if applicant_id is None:
            return {"status": "unavailable"}
        contributors.add(applicant_id)
        record_count += 1
    if len(contributors) < MIN_CONTRIBUTORS:
        return {"status": "suppressed", "minimum_distinct_contributors": MIN_CONTRIBUTORS}
    return {
        "status": "reported",
        "application_record_count": record_count,
        "minimum_distinct_contributors": MIN_CONTRIBUTORS,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", required=True, type=Path, help="existing opensist_dataset.json")
    sub = parser.add_subparsers(dest="command", required=True)
    search = sub.add_parser("search", help="match university or program names in the snapshot")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10, choices=range(1, 21), metavar="1..20")
    for command in ("show", "summary"):
        sub.add_parser(command).add_argument("program_id")
    args = parser.parse_args(argv)
    if args.command == "search" and not normalized(args.query):
        parser.error("query must not be blank")

    try:
        snapshot, metadata, programs = load_snapshot(args.snapshot)
        if args.command == "search":
            matches, total = search_programs(programs, args.query, args.limit)
            result = {**metadata, "matches": matches, "match_count": total}
        else:
            program = programs.get(args.program_id)
            if program is None:
                print("OpenSIST: project ID not found in this snapshot", file=sys.stderr)
                return 3
            result = {**metadata, "project": program}
            if args.command == "summary":
                result["summary"] = summarize(snapshot, args.program_id)
    except FileNotFoundError:
        print("OpenSIST: snapshot file not found", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"OpenSIST: cannot read snapshot ({exc.strerror})", file=sys.stderr)
        return 1
    except SnapshotError as exc:
        print(f"OpenSIST: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
