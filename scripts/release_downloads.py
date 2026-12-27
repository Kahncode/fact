"""
Fail on a release download outside the shared downloader, its pins and the Dockerfiles (`docs/guides/dependencies.md`).

A tool comes from an image or from the one install step ahead of the work (`scripts/install_tools.py`, through
`fact.core.release_download`: pinned, retried, cached in CI), never from a new `urlopen` or `curl` in a workflow, a
script or a test. `uv run python scripts/release_downloads.py` checks every tracked file (or the files given) and exits
1 naming each one; pre-commit and CI's `lint` job run it beside `docs_inert.py`. It refuses:

- a release URL (`.../releases/download/...`, `.../releases/latest/download/...`) anywhere but the allowed files;
- a download command (`curl`, `wget`, `Invoke-WebRequest`, `Invoke-RestMethod`) in a workflow or an action under
  `.github/`.

Prose is not code: `docs/` and Markdown files are not read. Allowed are `ALLOWED` (the downloader, the pins that name
their release, this check and its test) and every Dockerfile, which installs at build.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
ALLOWED = frozenset(
    {
        "core/src/fact/core/release_download.py",
        "core/src/fact/core/betterleaks.py",
        "core/src/fact/core/temporal_cli.py",
        "testing/temporal_test_server.py",
        "scripts/release_downloads.py",
        "scripts/tests/test_release_downloads.py",
    }
)
RELEASE_URL = re.compile(r"/releases/(?:latest/)?download/")
DOWNLOAD_COMMAND = re.compile(r"(?<![\w-])(curl|wget|Invoke-WebRequest|Invoke-RestMethod)(?![\w-])", re.IGNORECASE)
GUIDE = "docs/guides/dependencies.md"


def _skipped(name: str) -> bool:
    path = PurePosixPath(name)
    return (
        name in ALLOWED
        or path.parts[0] == "docs"
        or path.suffix.lower() == ".md"
        or path.name == "Dockerfile"
        or path.name.endswith(".Dockerfile")
    )


def _workflow(name: str) -> bool:
    return name.startswith(".github/") and PurePosixPath(name).suffix in {".yml", ".yaml"}


def check_text(name: str, text: str) -> list[str]:
    """Return a finding for each release download in the file `name` (repository-relative, POSIX) holding `text`."""
    if _skipped(name):
        return []
    findings: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        code = line.split("#", 1)[0] if _workflow(name) else line
        if RELEASE_URL.search(line):
            findings.append(f"{name}:{number}: downloads a release")
        elif _workflow(name) and (command := DOWNLOAD_COMMAND.search(code)):
            findings.append(f"{name}:{number}: downloads with {command.group(1)}")
    return [f"{finding}: install it ahead, through scripts/install_tools.py ({GUIDE})" for finding in findings]


def tracked_files(root: Path) -> list[str]:
    command = ["git", "ls-files", "-z"]
    listed = subprocess.run(command, cwd=root, capture_output=True, text=True, check=True).stdout  # noqa: S603
    return [name for name in listed.split("\0") if name]


def check(root: Path, names: list[str]) -> list[str]:
    findings: list[str] = []
    for name in names:
        try:
            text = (root / name).read_text(encoding="utf-8")
        except UnicodeDecodeError, OSError:
            continue
        findings += check_text(name, text)
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n\n")[0])
    parser.add_argument("files", nargs="*", type=Path, help="files to check (default: every tracked file)")
    parser.add_argument("--root", type=Path, default=ROOT, help="the repository root (default: this checkout)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    names = [(root / file).resolve().relative_to(root).as_posix() for file in args.files] or tracked_files(root)
    findings = check(root, names)
    for finding in findings:
        print(finding, file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
