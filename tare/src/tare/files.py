"""The files a measured tree holds: git's tracked files, or every file of a folder that is no repository."""

from __future__ import annotations

import os
from pathlib import Path

from tare.gitutil import git, is_repository

HEAD_BYTES = 1024
# Folders a tree that is no repository skips: tools' caches and installs, never sources.
SKIPPED_DIRS = {".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", "target", "dist", "build"}


def list_files(root: Path) -> list[str]:
    """Return the tree's files, relative POSIX paths, sorted: regular files only (no symlink, no submodule)."""
    if is_repository(root):
        names = [name for name in git(root, "ls-files", "-z").split("\0") if name]
    else:
        names = list(_walk(root))
    return sorted(name for name in names if (root / name).is_file() and not (root / name).is_symlink())


def _walk(root: Path) -> list[str]:
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [name for name in dirs if name not in SKIPPED_DIRS]
        base = Path(folder).relative_to(root)
        found += [(base / name).as_posix() for name in files]
    return found


def read_head(path: Path, size: int = HEAD_BYTES) -> str:
    """Return the start of a file as text, undecodable bytes replaced; empty when it cannot be read."""
    try:
        with path.open("rb") as handle:
            return handle.read(size).decode("utf-8", errors="replace")
    except OSError:
        return ""


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
