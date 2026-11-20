"""Run the ecourse component CLI, optionally from an explicit source checkout."""

import argparse
from pathlib import Path
import sys

bootstrap = argparse.ArgumentParser(add_help=False)
bootstrap.add_argument("--repo-root", type=Path)
options, remaining = bootstrap.parse_known_args()
if options.repo_root:
    sys.path[:0] = [str(options.repo_root / "src"), str(options.repo_root / "packages/skd-login-components/src")]
from skd_login_components.ecourse_cli import main

if __name__ == "__main__":
    raise SystemExit(main(remaining))
