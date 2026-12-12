"""
Fail on any reference to a path under `docs/` from code, scripts, tests, configs, Dockerfiles and workflows.

`docs/` is inert (AGENTS.md, Project-specific rules): nothing imports it, reads it at runtime or builds from it, so
deleting it breaks nothing. `uv run python scripts/docs_inert.py` checks every tracked file outside `docs/` (or the
files given) and exits 1 naming each reference; pre-commit and CI's `check` job run it beside `lint-imports`.

It looks at real reads, never prose in comments or docstrings:

- Python, from the syntax tree: an import of `docs`, a path built from `__file__`, `Path(...)`, `open(...)`,
  `os.path`, `joinpath` or `glob` that lands under the repository's `docs/` (`ROOT / "docs" / ...`, `Path("docs/x")`,
  `open(NAME)` with `NAME = "docs/x"`), and a command given to `subprocess` or `os.system` naming a path under it.
- TypeScript, JavaScript, JSON, YAML, TOML, CSS, HTML (`src`, `href`), Astro, shell and Dockerfiles, comments
  removed: a path naming `docs/` or under it, from the file or the repository root (`../docs/x`, `COPY docs ...`).
  A glob of the whole folder (`docs/**`, `!docs/**`) only filters it out, as CI's docs-only filter does; a URL path
  (`/docs/`, `.../main/docs/spec`) or the bare word `docs` names no file. No allowlist.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from docs_inert_python import check_python
from docs_inert_text import check_text, under_docs

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    text: str

    def __str__(self) -> str:
        """Name the file, line and reference, and what to do about it."""
        return f"{self.path}:{self.line}: reads docs/ ({self.text}); docs/ is inert, move the file next to its code"


def check_file(path: Path, root: Path) -> list[Finding]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError, OSError:
        return []
    lines = check_python(path, text, root) if path.suffix == ".py" else check_text(path, text, root)
    shown = path.relative_to(root).as_posix()
    return [Finding(shown, line, found) for line, found in sorted(lines.items())]


def tracked_files(root: Path) -> list[Path]:
    command = ["git", "ls-files", "-z"]
    listed = subprocess.run(command, cwd=root, capture_output=True, text=True, check=True).stdout  # noqa: S603
    return [root / name for name in listed.split("\0") if name]


def check(root: Path, files: list[Path]) -> list[Finding]:
    findings: list[Finding] = []
    for file in files:
        path = file if file.is_absolute() else root / file
        if path.is_file() and not under_docs(path, root):
            findings += check_file(path, root)
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("files", nargs="*", type=Path, help="files to check (default: every tracked file)")
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository root (default: this checkout)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    findings = check(root, [root / file for file in args.files] or tracked_files(root))
    for finding in findings:
        print(finding, file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
