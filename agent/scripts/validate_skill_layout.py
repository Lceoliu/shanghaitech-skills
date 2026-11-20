"""Validate required agent docs and the manifest-backed skill layout."""

from install_skills import AGENT_ROOT, SOURCE_ROOT, skill_names

REQUIRED_DOCS = (
    "architecture.md",
    "install.md",
    "security.md",
    "api-contracts.md",
    "core-login.md",
    "components.md",
    "testing.md",
)


def main() -> int:
    names = skill_names()
    required = {"Agent Pack README": AGENT_ROOT / "README.md"}
    required.update({doc: AGENT_ROOT / "docs" / doc for doc in REQUIRED_DOCS})
    required.update({name: SOURCE_ROOT / name / "SKILL.md" for name in names})

    failed = False
    for label, path in required.items():
        if not path.is_file() or not path.read_text(encoding="utf-8").strip():
            print(f"missing or empty {label}: {path}")
            failed = True
    if failed:
        return 1
    print(f"agent skill layout ok ({len(names)} installable skills)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
