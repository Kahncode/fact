"""LocalRunner checks git LFS files out, against a local bare repository holding one."""

import shutil
import subprocess
from pathlib import Path

import pytest
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.runners import LocalRunner, RunnerError

FULL_NAME = "acme/assets"


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607


def _spec() -> WorkspaceSpec:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch="fact/task-1", role="library")
    return WorkspaceSpec(run_id="run-1", task_key="gh:acme/widget#1", repos=[repo])


@pytest.mark.skipif(shutil.which("git-lfs") is None, reason="git LFS is not installed")
async def test_the_clone_holds_lfs_files_not_pointers(settings: Settings, tmp_path: Path) -> None:
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    for args in (["lfs", "install", "--local"], ["lfs", "track", "*.bin"], ["config", "user.name", "seed"]):
        _git(*args, cwd=seed)
    _git("config", "user.email", "seed@example.com", cwd=seed)
    (seed / "logo.bin").write_bytes(b"binary")
    _git("add", ".", cwd=seed)
    _git("commit", "-m", "logo", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    runner = LocalRunner(settings, remote_url=lambda _name: bare.as_uri())

    handle = await runner.prepare(_spec())

    assert (Path(handle.repos[FULL_NAME]) / "logo.bin").read_bytes() == b"binary"


async def test_a_host_without_git_lfs_fails_saying_so(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = LocalRunner(settings, remote_url=lambda _name: (tmp_path / "remote.git").as_uri())

    async def git(*args: str, cwd: Path) -> str:  # noqa: ARG001
        if args[0] == "lfs":
            msg = "git lfs install --local failed (1): git: 'lfs' is not a git command"
            raise RunnerError(msg)
        return ""

    monkeypatch.setattr(runner, "_git", git)

    with pytest.raises(RunnerError, match="git LFS is missing on the worker's host"):
        await runner.prepare(_spec())
