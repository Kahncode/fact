"""
Check the line and file sizes of a repository's Markdown: `python -m fact.sdk.markdown_check` (or `fact-markdown`).

It reads the tracked `.md` files, or with `--changed-since <ref>` only those the change touches, prints one line per
line or file over fact's limits (docs/spec/standard-workflow.md, Markdown limits) and exits 1 when there is any.
`--fix` first breaks the long prose lines. fact never runs it on a project: a project adds it to its CI
(`.github/actions/markdown`).
"""

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from fact.sdk.markdown_fix import fix
from fact.sdk.markdown_lines import problems


class GitError(Exception):
    """git could not list the files to check."""


def _git(root: Path, *args: str) -> list[str]:
    """Run a git command listing NUL-separated paths, relative to `root`."""
    try:
        done = subprocess.run(  # noqa: S603 - git, with our own arguments and a ref passed after `--end-of-options`
            ["git", *args],  # noqa: S607
            cwd=root,
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            check=False,
        )
    except OSError as exc:
        msg = f"git did not run in {root}: {exc}"
        raise GitError(msg) from exc
    if done.returncode != 0:
        msg = f"`git {' '.join(args)}` failed: {done.stderr.strip()}"
        raise GitError(msg)
    return [name for name in done.stdout.split("\0") if name]


def _listed(root: Path, changed_since: str | None) -> list[str]:
    if changed_since is None:
        return _git(root, "ls-files", "-z")
    if not changed_since:  # git reads `...HEAD` as `HEAD...HEAD`: no committed change, and no error
        msg = "--changed-since: the ref is empty"
        raise GitError(msg)
    diff = ("diff", "--name-only", "-z", "--relative", "--no-ext-diff", "--end-of-options")
    try:
        committed = _git(root, *diff, f"{changed_since}...HEAD", "--")
    except GitError as exc:
        msg = f"--changed-since {changed_since}: git cannot read this ref ({exc})"
        raise GitError(msg) from exc
    uncommitted = _git(root, *diff, "HEAD", "--")
    return committed + uncommitted + _git(root, "ls-files", "-z", "--others", "--exclude-standard")


def markdown_files(root: Path, exclude: Sequence[str] = (), changed_since: str | None = None) -> list[str]:
    """Return the `.md` files to check, as POSIX paths relative to `root`; deleted files and symlinks are left out."""
    found = []
    for name in sorted(set(_listed(root, changed_since))):
        path = PurePosixPath(name)
        if path.suffix != ".md" or any(path.full_match(glob) for glob in exclude):
            continue
        file = root / name
        if file.is_file() and not file.is_symlink():
            found.append(name)
    return found


def _check_file(root: Path, name: str, *, fixing: bool) -> list[str]:
    file = root / name
    try:
        text = file.read_bytes().decode("utf-8")  # bytes: the line endings stay as they are
    except UnicodeDecodeError:
        return [f"{name}: not UTF-8 text"]
    if fixing and (fixed := fix(text)) != text:
        file.write_bytes(fixed.encode("utf-8"))
        text = fixed
    return problems(name, text)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fact-markdown", description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("root", nargs="?", default=".", type=Path, help="the repository's root")
    parser.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="leave out these paths")
    parser.add_argument("--changed-since", metavar="REF", help="check only the files changed since this ref")
    parser.add_argument("--fix", action="store_true", help="break the long prose lines, then report what is left")
    args = parser.parse_args(argv)
    root: Path = args.root.resolve()
    if not root.is_dir():
        print(f"{args.root}: no such folder", file=sys.stderr)  # noqa: T201
        return 2
    try:
        files = markdown_files(root, args.exclude, args.changed_since)
    except GitError as exc:
        print(exc, file=sys.stderr)  # noqa: T201
        return 2
    found = [problem for name in files for problem in _check_file(root, name, fixing=args.fix)]
    for problem in found:
        print(problem, file=sys.stderr)  # noqa: T201
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
