"""A file GitHub would refuse never enters a commit fact makes: the rest is committed and the step warns of it."""

# ruff: noqa: F811 - the tests take the fixtures imported from test_checkpoint by name

import shutil
import sys
from pathlib import Path

import httpx
import pytest
from fact.core.git_inputs import CheckpointInput
from fact.core.step_inputs import ShellStepInput
from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker import large_files
from fact.worker.activities.push import PushActivities
from fact.worker.activities.shell import ShellActivities
from fact.worker.plan_land import commit_pending
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from fact.worker.workspace_git import WorkspaceGit
from temporalio.testing import ActivityEnvironment
from test_checkpoint import (  # noqa: F401 - the fixtures
    BRANCH,
    REPOS,
    _git,
    handle,
    remotes,
    reporter,
    repos,
    runner,
)

LIMIT = 1024 * 1024
DUMP = "out [1]/core dümp.46076"  # a new folder, a space, a non-ASCII letter and what a pathspec could glob


@pytest.fixture(autouse=True)
def small_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(large_files, "MAX_FILE_BYTES", LIMIT)


def _dump(clone: Path, name: str = DUMP) -> None:
    (clone / name).parent.mkdir(exist_ok=True)
    (clone / name).write_bytes(b"\0" * (2 * LIMIT))


async def _steps(client: httpx.AsyncClient, run_id: str, stage: str) -> list[dict]:
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    return [s for s in steps if s["stage_id"] == stage]


def _assert_warns_of_the_dump(step: dict) -> None:
    assert DUMP in step["outputs"]["warning"]
    assert "2.0 MB" in step["outputs"]["warning"]


@pytest.mark.parametrize("source", [True, False])
async def test_a_lint_step_never_commits_a_file_over_the_limit(
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    source: bool,  # noqa: FBT001
) -> None:
    clone = Path(handle.repos[REPOS[0]])
    (clone / ".fact").mkdir()
    lint = f'{Path(sys.executable).as_posix()}", "-c", "pass'
    (clone / ".fact" / "repo.yaml").write_text(f'lint:\n  - ["{lint}"]\n', encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", "config", cwd=clone)
    _dump(clone)
    if source:
        (clone / "README.md").write_text("fixed\n", encoding="utf-8")
    spec = ShellStepInput(
        run_id=handle.run_id,
        stage_id="lint",
        attempt=1,
        handle=handle,
        repo=REPOS[0],
        check="lint",
        commit_message="style: lint fixes",
    )

    result = await ActivityEnvironment().run(ShellActivities(runner, reporter).shell_step, spec)

    assert ("fix_commit" in result.outputs) is source
    assert _git("log", "-1", "--format=%s", cwd=clone) == ("style: lint fixes" if source else "config")
    if source:
        assert _git("show", "--name-only", "--format=", "HEAD", cwd=clone) == "README.md"
    assert (clone / DUMP).exists()
    (step,) = await _steps(client, handle.run_id, "lint")
    _assert_warns_of_the_dump(step)


@pytest.mark.parametrize("source", [True, False])
async def test_a_checkpoint_before_a_wait_leaves_the_large_file_and_is_not_dirty(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
    source: bool,  # noqa: FBT001
) -> None:
    clone = Path(handle.repos[REPOS[0]])
    _dump(clone)
    if source:
        (clone / "app.py").write_text("print()\n", encoding="utf-8")
    spec = CheckpointInput(
        run_id=handle.run_id, handle=handle, repos=repos, wip="wip: implement #1 before a wait", before_wait=True
    )

    result = await ActivityEnvironment().run(PushActivities(runner, None, reporter).checkpoint, spec)

    assert (result.dirty, result.warning, result.recorded) == ([], None, True)
    assert set(result.pushed) == ({REPOS[0]} if source else set())
    if source:
        files = _git("ls-tree", "-r", "--name-only", BRANCH, cwd=remotes[REPOS[0]])
        assert files.splitlines() == ["README.md", "app.py"]
    (step,) = await _steps(client, handle.run_id, "checkpoint")
    _assert_warns_of_the_dump(step)


@pytest.mark.skipif(shutil.which("git-lfs") is None, reason="git-lfs is not installed")
async def test_a_file_git_lfs_tracks_is_committed_whatever_its_size(
    runner: LocalRunner, handle: WorkspaceHandle
) -> None:
    clone = Path(handle.repos[REPOS[0]])
    _git("lfs", "install", "--local", cwd=clone)
    _git("lfs", "track", "*.bin", cwd=clone)
    _dump(clone, "model.bin")

    made = await commit_pending(WorkspaceGit(runner, handle, str(clone)), lambda _line: None)

    assert made == (True, [])
    assert "model.bin" in _git("show", "--name-only", "--format=", "HEAD", cwd=clone).splitlines()
