"""
Fail on any process liveness check but `process_alive` (testing skill, Processes, files and ports).

    uv run python scripts/process_liveness.py

On Windows psutil counts an exited process as running while any handle to it is open, and there is no zombie status:
psutil's `is_running` and `pid_exists`, its zombie status and a signal 0 sent with `os.kill` all say a process that
ended is alive. `fact.core.process_records.process_alive` is the one check, in code and tests. This scans the tracked
`.py` files of the Python packages, `scripts/`, `testing/` and the root `conftest.py` (`process_records.py` itself left
out), prints one line per call, `path:line: <rule>`, and exits 1; with none it prints nothing and exits 0. There is no
allow comment. CI's `lint` job and `scripts/check.py lint` run it.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("core/", "cli/", "worker/", "harness/", "api/", "sdk/", "scripts/", "testing/")
FILES = frozenset({"conftest.py"})
EXEMPT = frozenset({"core/src/fact/core/process_records.py"})  # where `process_alive` is
RULE = "use fact.core.process_records.process_alive"
# the zombie status split, so this file never matches itself
CALL = re.compile(r"\.is_running\(|pid_exists\(|STATUS_" + r"ZOMBIE|os\.kill\([^,()]+,\s*0\s*\)")


def is_checked(path: str) -> bool:
    """Tell whether a repository-relative POSIX path is a Python file the check scans."""
    return path.endswith(".py") and (path in FILES or path.startswith(FOLDERS)) and path not in EXEMPT


def tracked_files(root: Path) -> list[str]:
    command = ["git", "-c", "core.quotepath=off", "ls-files", "-z"]
    listed = subprocess.run(command, cwd=root, capture_output=True, text=True, check=True).stdout  # noqa: S603
    return [name for name in listed.split("\0") if name]


def found_calls(root: Path, paths: list[str]) -> list[tuple[str, int]]:
    """Return each (path, line) of a liveness call in the checked paths, in order; a deleted tracked file is skipped."""
    found = []
    for path in paths:
        file = root / path
        if is_checked(path) and file.is_file():
            with file.open(encoding="utf-8", errors="replace") as text:
                found += [(path, number) for number, line in enumerate(text, 1) if CALL.search(line)]
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository root (default: this checkout)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    found = found_calls(root, tracked_files(root))
    for path, line in found:
        print(f"{path}:{line}: {RULE}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
