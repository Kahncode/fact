"""LocalRunner across processes: separate runner instances share only the disk, as two workers do."""

import asyncio
import subprocess
from pathlib import Path

import pytest
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.runners import LocalRunner

FULL_NAME = "acme/widget"
BRANCH = "fact/gh-106"


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    (seed / "README.md").write_text("hello\n", encoding="utf-8")
    _git("add", ".", cwd=seed)
    _git("-c", "user.name=seed", "-c", "user.email=seed@example.com", "commit", "-m", "init", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    return bare


def _runner(settings: Settings, remote: Path) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda _name: remote.as_uri())


def _spec(run_id: str) -> WorkspaceSpec:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=BRANCH)
    return WorkspaceSpec(run_id=run_id, task_key="gh:acme/widget#106", repos=[repo])


async def test_a_second_attempt_never_deletes_the_workspace_the_first_returns(
    settings: Settings, remote: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale, retry = _runner(settings, remote), _runner(settings, remote)
    inside, release = asyncio.Event(), asyncio.Event()
    clone = stale._clone  # noqa: SLF001

    async def slow_clone(repo: RepoCheckout, path: Path, *, shallow: bool = False) -> str:
        branch = await clone(repo, path, shallow=shallow)
        inside.set()
        await release.wait()  # Temporal has given up on this attempt, which still runs
        return branch

    monkeypatch.setattr(stale, "_clone", slow_clone)
    first_task = asyncio.create_task(stale.prepare(_spec("run-a")))
    await inside.wait()
    second_task = asyncio.create_task(retry.prepare(_spec("run-a")))
    release.set()
    first: WorkspaceHandle = await first_task
    second = await second_task

    assert second == first
    assert (Path(first.repos[FULL_NAME]) / "README.md").is_file()
    assert (Path(first.root) / "WORKSPACE.md").is_file()
