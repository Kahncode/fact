"""The `push_branch` tests' world: a recording `LocalRunner`, a clone on a branch and its local bare remote."""

import hashlib
import shutil
import subprocess
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path

import pytest
from fact.core.settings import Settings
from fact.core.types import WorkspaceHandle
from fact.worker.git_token import auth_header
from fact.worker.runners import ExecOutput, LocalRunner
from fact.worker.workspace_git import WorkspaceGit

TOKEN = "ghs_push_secret_123"  # noqa: S105 - fake
BRANCH = "fact/gh-111"
SECRETS = [TOKEN, auth_header(TOKEN).rpartition(" ")[2]]


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


def _has_lfs() -> bool:
    return shutil.which("git-lfs") is not None


def _commit_lfs(worktree: Path, name: str, content: bytes) -> str:
    """Commit `name` as an LFS object (`*.bin` tracked); return its oid."""
    _git("lfs", "install", "--local", cwd=worktree)  # also installs git-lfs's own pre-push hook, which must not run
    _git("lfs", "track", "*.bin", cwd=worktree)
    (worktree / name).write_bytes(content)
    _git("add", ".gitattributes", name, cwd=worktree)
    _git("commit", "-m", f"add {name}", cwd=worktree)
    return hashlib.sha256(content).hexdigest()


def _lfs_pushes(runner: RecordingRunner) -> list[list[str]]:
    """Return the object ids of each `git lfs push` the runner ran."""
    start = len(runner.fact_git.argv([]))
    return [argv[start + 4 :] for argv, _ in runner.calls if argv[start : start + 2] == ["lfs", "push"]]


class RecordingRunner(LocalRunner):
    """The local runner, recording each command's argv and the env its caller gave."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def exec(  # noqa: PLR0913 - the `Runner` protocol's
        self,
        handle: WorkspaceHandle,
        argv: Sequence[str],
        cwd: Path | str | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
        *,
        stdin: bytes | None = None,
        merge_stderr: bool = True,
        grace: float = 0.0,
    ) -> AsyncIterator[ExecOutput]:
        self.calls.append((list(argv), dict(env or {})))
        return super().exec(handle, argv, cwd, env, timeout, stdin=stdin, merge_stderr=merge_stderr, grace=grace)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "remote.git"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    return bare


@pytest.fixture
def worktree(tmp_path: Path, remote: Path) -> Path:
    work = tmp_path / "work"
    _git("clone", remote.as_uri(), str(work), cwd=tmp_path)
    _git("config", "user.name", "t", cwd=work)
    _git("config", "user.email", "t@example.com", cwd=work)
    _git("config", "commit.gpgsign", "false", cwd=work)
    _git("checkout", "-b", BRANCH, cwd=work)
    (work / "a.txt").write_text("a\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-m", "work", cwd=work)
    return work


@pytest.fixture
def runner(settings: Settings) -> RecordingRunner:
    return RecordingRunner(settings)


def _clone(runner: LocalRunner, worktree: Path) -> WorkspaceGit:
    handle = WorkspaceHandle(run_id="r1", root=str(worktree.parent), task_queue="sandbox", repos={"a/b": str(worktree)})
    return WorkspaceGit(runner, handle, str(worktree))
