"""Run git with argument lists, as on every platform."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


class GitError(RuntimeError):
    pass


def git(cwd: Path, *argv: str, env: dict[str, str] | None = None) -> str:
    """Run `git <argv>` in `cwd` and return its stdout; raise `GitError` with its stderr when it fails."""
    program = shutil.which("git")
    if program is None:
        msg = "git is not on PATH"
        raise GitError(msg)
    done = subprocess.run(
        [program, "-c", "core.quotepath=off", *argv],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env={**os.environ, **env} if env else None,
    )
    if done.returncode != 0:
        msg = f"git {' '.join(argv)} failed in {cwd}: {done.stderr.strip()}"
        raise GitError(msg)
    return done.stdout


def is_repository(path: Path) -> bool:
    try:
        return git(path, "rev-parse", "--is-inside-work-tree").strip() == "true"
    except GitError:
        return False


def toplevel(path: Path) -> Path:
    return Path(git(path, "rev-parse", "--show-toplevel").strip())


def version() -> str:
    return git(Path.cwd(), "--version").strip().removeprefix("git version ")
