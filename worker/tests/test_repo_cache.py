"""A light workspace on LocalRunner: worktrees of the repository cache, fetched again on each prepare."""

import subprocess
from pathlib import Path

import pytest
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceSpec
from fact.worker.runners import LocalRunner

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


async def test_a_light_workspace_is_a_worktree_of_the_cache_and_the_next_one_fetches_what_was_pushed(
    settings: Settings, remote: Path, tmp_path: Path
) -> None:
    runner = LocalRunner(settings, remote_url=lambda _name: remote.as_uri())
    first = await runner.prepare(_spec("run-1"))
    worktree = Path(first.repos[FULL_NAME])
    assert (worktree / ".git").is_file()  # a worktree, not a clone
    assert _git("config", "user.name", cwd=worktree) == "fact"
    _commit(worktree, "spec.md", BRANCH)  # a checkpoint pushes through the cache's `origin`
    await runner.teardown(first)
    _commit(tmp_path / "seed", "moved.md", "main")  # the default branch moves meanwhile

    second = await runner.prepare(_spec("run-2"))

    worktree = Path(second.repos[FULL_NAME])
    assert (worktree / "spec.md").is_file()  # the task branch resumed from what was pushed
    assert _git("log", "-1", "--format=%s", "origin/main", cwd=worktree) == "moved.md"  # fetched again
    cache = settings.data_dir / "repos" / "cache" / "acme.widget.git"
    common = _git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=worktree)
    assert common == str(cache)
    await runner.teardown(second)
