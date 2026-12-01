"""A project's pinned checkouts on disk, `pinned_dir/projects/<project>/<sha>`: which projects have some, removing them."""

import contextlib
import os
import shutil
from collections.abc import Callable
from pathlib import Path

from fact.core.pins import PROJECTS_SUBDIR, TRASH_PREFIX
from fact.worker.runners.workspace_files import make_writable_and_retry


def pinned_projects(pinned_dir: Path) -> set[str]:
    """Return each project with a folder under `pinned_dir/projects/`, pinned or being removed."""
    folder = pinned_dir / PROJECTS_SUBDIR
    if not folder.is_dir():
        return set()
    return {p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")}


def remove_project_pins(pinned_dir: Path, project: str) -> None:
    """
    Delete `pinned_dir/projects/<project>/`: each checkout renamed `.trash-<name>.<pid>` first, then the folder.

    The rename keeps a checkout deleted half way from being taken for a pin; another process removing the same
    folder (the control worker and a runner share `pinned_dir` in dev) is not an error. Raise `OSError` when a
    checkout cannot be renamed or deleted (a file still held on Windows): the caller tries again later.
    """
    folder = pinned_dir / PROJECTS_SUBDIR / project
    if not folder.is_dir():
        return
    for child in sorted(folder.iterdir()):
        trash = child
        if not child.name.startswith(TRASH_PREFIX):
            trash = child.with_name(f"{TRASH_PREFIX}{child.name}.{os.getpid()}")
            try:
                child.rename(trash)
            except FileNotFoundError:
                continue  # another process took it
        if trash.is_dir() and not trash.is_symlink():
            shutil.rmtree(trash, onexc=_writable_unless_gone)
        else:
            trash.unlink(missing_ok=True)
    with contextlib.suppress(FileNotFoundError):
        folder.rmdir()


def _writable_unless_gone(func: Callable[[str], object], path: str, exc: BaseException) -> None:
    if not isinstance(exc, FileNotFoundError):
        make_writable_and_retry(func, path, exc)
