"""A light workspace on LocalRunner: clones of the repository cache sharing its objects, fetched again on each prepare."""

import asyncio
import subprocess
from collections.abc import Sequence
from pathlib import Path, PurePath

import pytest
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.runners import LocalRunner
from fact.worker.runners.base import RunnerError
from fact.worker.runners.repo_cache import CachedCheckout, check_out

FULL_NAME = "acme/widget"
BRANCH = "fact/draft-1"


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603, S607
    return result.stdout.strip()


def _commit(clone: Path, name: str, branch: str) -> None:
    (clone / name).write_text(f"{name}\n", encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git("-c", "user.name=p", "-c", "user.email=p@example.com", "commit", "-m", name, cwd=clone)
    _git("push", "origin", f"HEAD:{branch}", cwd=clone)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("clone", str(bare), str(seed), cwd=tmp_path)
    _commit(seed, "README.md", "main")
    return bare


def _spec(run_id: str) -> WorkspaceSpec:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=BRANCH)
    return WorkspaceSpec(run_id=run_id, task_key="fact:acme/draft-1", repos=[repo], light=True, shallow=True)


async def test_a_light_workspace_shares_the_cache_s_objects_and_the_next_one_fetches_what_was_pushed(
    settings: Settings, remote: Path, tmp_path: Path
) -> None:
    runner = LocalRunner(settings, remote_url=lambda _name: remote.as_uri())
    first = await runner.prepare(_spec("run-1"))
    worktree = Path(first.repos[FULL_NAME])
    assert (worktree / ".git").is_dir()  # its own repository: HEAD, index and commits apart from the cache's
    assert _git("config", "user.name", cwd=worktree) == "fact"
    _commit(worktree, "spec.md", BRANCH)  # a checkpoint pushes through the cache's `origin`
    await runner.teardown(first)
    _commit(tmp_path / "seed", "moved.md", "main")  # the default branch moves meanwhile

    second = await runner.prepare(_spec("run-2"))

    worktree = Path(second.repos[FULL_NAME])
    assert (worktree / "spec.md").is_file()  # the task branch resumed from what was pushed
    assert _git("log", "-1", "--format=%s", "origin/main", cwd=worktree) == "moved.md"  # fetched again
    cache = settings.data_dir / "repos" / "cache" / "acme.widget.git"
    alternates = (worktree / ".git" / "objects" / "info" / "alternates").read_text(encoding="utf-8")
    assert Path(alternates.strip()) == cache / "objects"  # the objects borrowed, not copied
    assert _git("remote", "get-url", "origin", cwd=worktree) == remote.as_uri()
    await runner.teardown(second)


async def _host_git(args: Sequence[str], cwd: PurePath, *, network: bool = False) -> str:  # noqa: ARG001
    argv = ["git", *args]
    result = await asyncio.to_thread(subprocess.run, argv, cwd=cwd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RunnerError(result.stderr)
    return result.stdout.strip()


def _checkout(remote: Path, cache: Path, path: Path, branch: str) -> CachedCheckout:
    repo = RepoCheckout(full_name=FULL_NAME, default_branch="main", branch=branch)
    return CachedCheckout(repo, cache, path, remote.as_uri(), blobless=True)


async def test_runs_sharing_a_cache_and_a_path_in_their_own_containers_keep_their_own_branches(
    remote: Path, tmp_path: Path
) -> None:
    # two docker containers: one cache volume, the same `/workspace/widget` path in each, neither sees the other's
    cache, path, hidden = tmp_path / "cache" / "acme.widget.git", tmp_path / "workspace" / "widget", tmp_path / "a"
    cache.parent.mkdir()
    path.parent.mkdir()
    await check_out(_host_git, _checkout(remote, cache, path, "fact/plan-a"), ("fact", "fact@example.com"))
    path.rename(hidden)  # run A's container: out of run B's sight

    await check_out(_host_git, _checkout(remote, cache, path, "fact/plan-b"), ("fact", "fact@example.com"))

    assert _git("branch", "--show-current", cwd=hidden) == "fact/plan-a"
    assert _git("branch", "--show-current", cwd=path) == "fact/plan-b"
    _commit(hidden, "a.md", "fact/plan-a")  # A's checkpoint lands on A's branch
    assert _git("ls-tree", "--name-only", "fact/plan-a", cwd=remote).splitlines() == ["README.md", "a.md"]
    assert not (cache / "worktrees").exists()  # nothing registered in the shared cache to prune
