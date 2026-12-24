"""Install the ShanghaiTech Agent Pack into a local skills directory."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = AGENT_ROOT / "skills"
CATALOG = SOURCE_ROOT / "skd-campus" / "references" / "platforms.json"
FOUNDATION_SKILLS = ("skd-campus", "skd-login-core", "skd-login-components", "skd-course-hub",
                     "skd-deadlines", "skd-campus-center")

TARGET_DIRS = {
    "codex": Path.home() / ".agents" / "skills",
    "claude": Path.home() / ".claude" / "skills",
    "cursor": Path.home() / ".cursor" / "skills",
    "antigravity": Path.home() / ".gemini" / "antigravity" / "skills",
}


def skill_names() -> tuple[str, ...]:
    platforms = json.loads(CATALOG.read_text(encoding="utf-8"))
    adapters = (item["skill"] for item in platforms if item["status"] == "packaged")
    submitters = (item["submission_skill"] for item in platforms if item.get("submission_skill"))
    return tuple(sorted(set((*FOUNDATION_SKILLS, *adapters, *submitters))))


def main() -> int:
    available = skill_names()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List installable skills without installing")
    parser.add_argument("--target", choices=sorted(TARGET_DIRS), help="Agent skill directory convention")
    parser.add_argument("--skill", choices=(*available, "all"), default="all", help="Skill to install")
    parser.add_argument("--dest", type=Path, help="Override destination skills directory")
    args = parser.parse_args()
    if args.list:
        print("\n".join(available))
        return 0
    if not args.target:
        parser.error("--target is required when installing")

    dest_root = args.dest or TARGET_DIRS[args.target]
    names = available if args.skill == "all" else (args.skill,)
    if args.skill == "skd-campus-center":
        names += ("skd-campus-mail", "skd-piazza-content")
    for name in names:
        if not (SOURCE_ROOT / name / "SKILL.md").is_file():
            parser.error(f"missing skill source: {SOURCE_ROOT / name}")
    for name in names:
        dest = dest_root / name
        shutil.copytree(
            SOURCE_ROOT / name,
            dest,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        print(f"installed {name} -> {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
