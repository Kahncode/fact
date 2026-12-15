"""
Fail on any tracked code file over 300 lines (AGENTS.md, Critical rules, Quality gates).

    uv run python scripts/file_lengths.py

The limit is for code people write: tracked `.py`, `.ts`, `.tsx`, `.js` and `.css` files, the generated ones AGENTS.md
exempts left out (`GENERATED`). It prints one line per file over the limit, `path: N lines (limit 300)`, and exits 1;
with none it prints nothing and exits 0. CI's `lint`, `web` and `site` jobs and `scripts/check.py lint` run it.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
LIMIT = 300
CODE_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".js", ".css"})
# generated, never edited by hand: the API types (`pnpm gen:api`) and the token block of `scripts/design_system.py`
GENERATED = frozenset({"web/src/api/schema.ts", "web/src/styles/index.css"})


def is_checked(path: str) -> bool:
    """Tell whether a repository-relative POSIX path is code the limit applies to."""
    return PurePosixPath(path).suffix in CODE_SUFFIXES and path not in GENERATED


def tracked_files(root: Path) -> list[str]:
    command = ["git", "-c", "core.quotepath=off", "ls-files", "-z"]
    listed = subprocess.run(command, cwd=root, capture_output=True, text=True, check=True).stdout  # noqa: S603
    return [name for name in listed.split("\0") if name]


def line_count(path: Path) -> int:
    with path.open("rb") as file:
        return sum(1 for _ in file)


def too_long(root: Path, paths: list[str]) -> list[tuple[str, int]]:
    """Return each checked path over the limit with its line count, in order; a tracked file deleted on disk is skipped."""
    found = []
    for path in paths:
        file = root / path
        if is_checked(path) and file.is_file():
            lines = line_count(file)
            if lines > LIMIT:
                found.append((path, lines))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository root (default: this checkout)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    found = too_long(root, tracked_files(root))
    for path, lines in found:
        print(f"{path}: {lines} lines (limit {LIMIT})", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
