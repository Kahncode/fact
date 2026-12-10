"""A temporary git worktree of the measured repository, moved from one commit to the next."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from tare.gitutil import GitError, git

# The measured files are read as text: an LFS object stays a pointer, and nothing is downloaded.
NO_LFS = {"GIT_LFS_SKIP_SMUDGE": "1"}


class Worktree:
    def __init__(self, repo: Path, path: Path) -> None:
        self.repo = repo
        self.path = path

    def checkout(self, sha: str) -> Path:
        """Check the commit out, with nothing left of the previous one, and return the tree's folder."""
        git(self.path, "checkout", "--quiet", "--detach", "--force", sha, env=NO_LFS)
        git(self.path, "clean", "-ffdxq")
        return self.path


def _writable(function, path, _error) -> None:  # noqa: ANN001 (shutil.rmtree's onexc)
    """Windows refuses to delete a read-only file (git's objects): make it writable and try again."""
    Path(path).chmod(stat.S_IWRITE)
    function(path)


@contextmanager
def worktree(repo: Path, sha: str) -> Iterator[Worktree]:
    folder = Path(tempfile.mkdtemp(prefix="tare-"))
    path = folder / "tree"
    git(repo, "worktree", "add", "--quiet", "--detach", "--no-checkout", str(path), sha, env=NO_LFS)
    try:
        yield Worktree(repo, path)
    finally:
        with suppress(GitError):
            git(repo, "worktree", "remove", "--force", str(path))
        if os.name == "nt":
            shutil.rmtree(folder, onexc=_writable)
        else:
            shutil.rmtree(folder, ignore_errors=True)
        git(repo, "worktree", "prune")
