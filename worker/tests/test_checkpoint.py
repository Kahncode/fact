"""
`checkpoint` on `LocalRunner` against local bare remotes: push every repository with new commits, or record nothing.

A foreign push (the remote branch moved on) is reported, never forced over; any other failure is retried, then a
warning on the step.
"""

import dataclasses
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.settings import Settings
from fact.core.types import RepoCheckout, WorkspaceHandle, WorkspaceSpec
from fact.worker.activities.push import PushActivities
from fact.worker.activities.workspace import WorkspaceActivities
from fact.worker.push_errors import PushError
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from fact.worker.runners.workspace_files import make_writable_and_retry
from temporalio.common import RetryPolicy
from temporalio.testing import ActivityEnvironment

BRANCH = "fact/task-220"
REPOS = ["acme/one", "acme/two"]


def _git(*args: str, cwd: Path) -> str:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)  # noqa: S603, S607
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _commit(clone: Path, name: str) -> str:
    (clone / name).write_text(f"{name}\n", encoding="utf-8")
    _git("add", ".", cwd=clone)
    _git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-m", f"add {name}", cwd=clone)
    return _git("rev-parse", "HEAD", cwd=clone)


@pytest.fixture
def remotes(tmp_path: Path) -> dict[str, Path]:
    """One bare remote per repository, each with a `main`."""
    found = {}
    for name in REPOS:
        bare, seed = tmp_path / f"{name.replace('/', '-')}.git", tmp_path / f"seed-{name.replace('/', '-')}"
        _git("init", "--bare", "-b", "main", str(bare), cwd=tmp_path)
        _git("clone", str(bare), str(seed), cwd=tmp_path)
        _commit(seed, "README.md")
        _git("push", "origin", "HEAD:main", cwd=seed)
        found[name] = bare
    return found


@pytest.fixture
def runner(settings: Settings, remotes: dict[str, Path]) -> LocalRunner:
    return LocalRunner(settings, remote_url=lambda name: remotes[name].as_uri())


@pytest.fixture
def reporter(client: httpx.AsyncClient, tmp_path: Path) -> StepReporter:
    return StepReporter("http://test", client, log_dir=tmp_path / "logs")


@pytest.fixture
def repos() -> list[RepoCheckout]:
    return [RepoCheckout(full_name=name, default_branch="main", branch=BRANCH) for name in REPOS]


@pytest.fixture
async def handle(
    runner: LocalRunner, reporter: StepReporter, run_id: str, repos: list[RepoCheckout]
) -> WorkspaceHandle:
    spec = WorkspaceSpec(run_id=run_id, task_key="gh:acme/one#220", repos=repos)
    return await ActivityEnvironment().run(WorkspaceActivities(runner, reporter).prepare_workspace, spec)


async def _checkpoint(  # noqa: PLR0913 - the activity's input, spelled out
    push: PushActivities,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    *,
    pushed: set[str] | None = None,
    env: ActivityEnvironment | None = None,
    attempt: int = 1,
    wip: str = "",
) -> CheckpointResult:
    spec = CheckpointInput(
        run_id=handle.run_id, handle=handle, repos=repos, pushed_heads=sorted(pushed or ()), attempt=attempt, wip=wip
    )
    return await (env or ActivityEnvironment()).run(push.checkpoint, spec)


async def _checkpoint_steps(client: httpx.AsyncClient, run_id: str) -> list[dict]:
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    return [s for s in steps if s["stage_id"] == "checkpoint"]


async def test_pushes_every_repository_with_new_commits_in_one_step(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    heads = {name: _commit(Path(handle.repos[name]), f"{name.split('/')[1]}.txt") for name in REPOS}

    result = await _checkpoint(push, handle, repos)

    assert (result.pushed, result.recorded, result.foreign, result.warning) == (heads, True, None, None)
    assert {name: _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remotes[name]) for name in REPOS} == heads
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert (step["executor"], step["outcome"], step["outputs"]["pushed"]) == ("shell", "passed", heads)
    log = (await client.get(f"/api/v1/artifacts/{step['log_ref']}")).text
    assert "$ git push --no-verify" in log

    again = await _checkpoint(push, handle, repos, pushed=set(heads.values()))  # nothing new since
    assert again == CheckpointResult()
    assert len(await _checkpoint_steps(client, handle.run_id)) == 1


async def test_a_step_that_committed_nothing_records_no_checkpoint(
    runner: LocalRunner, reporter: StepReporter, client: httpx.AsyncClient, handle: WorkspaceHandle, repos: list
) -> None:
    assert await _checkpoint(PushActivities(runner, None, reporter), handle, repos) == CheckpointResult()
    assert await _checkpoint_steps(client, handle.run_id) == []


async def test_a_clone_with_uncommitted_changes_is_reported_dirty(
    runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle, repos: list
) -> None:
    one, two = (Path(handle.repos[name]) for name in REPOS)
    (one / "README.md").write_text("edited\n", encoding="utf-8")
    (two / "new.txt").write_text("untracked\n", encoding="utf-8")
    push = PushActivities(runner, None, reporter)

    assert await _checkpoint(push, handle, repos) == CheckpointResult(dirty=REPOS)

    _git("checkout", "--", "README.md", cwd=one)
    (two / "new.txt").unlink()
    assert await _checkpoint(push, handle, repos) == CheckpointResult()


WIP = "wip: implement #1 ended failed_error, uncommitted work"


async def test_a_failed_step_s_uncommitted_work_is_pushed_as_one_wip_commit(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    one = Path(handle.repos[REPOS[0]])
    (one / "README.md").write_text("edited\n", encoding="utf-8")
    (one / "new.txt").write_text("untracked\n", encoding="utf-8")
    (one / ".gitignore").write_text("*.log\n", encoding="utf-8")
    (one / "debug.log").write_text("ignored\n", encoding="utf-8")

    result = await _checkpoint(PushActivities(runner, None, reporter), handle, repos, wip=WIP)

    head = _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remotes[REPOS[0]])
    assert (result.pushed, result.wip, result.dirty) == ({REPOS[0]: head}, {REPOS[0]: head}, [])
    assert result.committed == [REPOS[0]]
    assert _git("log", "-1", "--format=%s", head, cwd=one) == WIP
    assert _git("show", "--name-only", "--format=", head, cwd=one).split() == [".gitignore", "README.md", "new.txt"]
    assert _git("branch", "--list", BRANCH, cwd=remotes[REPOS[1]]) == ""  # a clean clone commits nothing
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outcome"] == "passed"
    assert f"git commit --no-verify -m {WIP!r}" in (await client.get(f"/api/v1/artifacts/{step['log_ref']}")).text


async def test_a_wip_checkpoint_after_a_commit_reports_no_wip(
    runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle, repos: list[RepoCheckout]
) -> None:
    head = _commit(Path(handle.repos[REPOS[0]]), "done.txt")  # committed by the session, nothing left uncommitted

    result = await _checkpoint(PushActivities(runner, None, reporter), handle, repos, wip=WIP)

    assert (result.pushed, result.wip, result.committed) == ({REPOS[0]: head}, {}, [])


async def test_a_resumed_branch_nobody_committed_to_is_not_pushed_again(
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    run_id: str,
) -> None:
    push = PushActivities(runner, None, reporter)
    _commit(Path(handle.repos[REPOS[0]]), "earlier.txt")
    await _checkpoint(push, handle, repos)  # an earlier run's checkpoint
    shutil.rmtree(handle.root, onexc=make_writable_and_retry)

    resumed = await ActivityEnvironment().run(
        WorkspaceActivities(runner, reporter).prepare_workspace,
        WorkspaceSpec(run_id=run_id, task_key="gh:acme/one#220", repos=repos),
    )

    assert await _checkpoint(push, resumed, repos) == CheckpointResult()  # its head is the remote's: nothing to push


async def test_a_foreign_push_is_reported_and_never_forced_over(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
    tmp_path: Path,
) -> None:
    other = tmp_path / "someone-else"
    _git("clone", str(remotes[REPOS[0]]), str(other), cwd=tmp_path)
    _git("checkout", "-b", BRANCH, cwd=other)
    theirs = _commit(other, "theirs.txt")
    _git("push", "origin", BRANCH, cwd=other)
    _commit(Path(handle.repos[REPOS[0]]), "ours.txt")

    result = await _checkpoint(PushActivities(runner, None, reporter), handle, repos)

    assert result.foreign is not None
    assert theirs in result.foreign
    assert result.pushed == {}
    assert _git("rev-parse", f"refs/heads/{BRANCH}", cwd=remotes[REPOS[0]]) == theirs  # never forced
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outcome"] == "needs_human"


async def test_another_push_failure_retries_then_warns_on_the_last_attempt(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remotes: dict[str, Path],
) -> None:
    push = PushActivities(runner, None, reporter)
    _commit(Path(handle.repos[REPOS[1]]), "two.txt")
    shutil.rmtree(remotes[REPOS[1]], onexc=make_writable_and_retry)  # the remote is gone

    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, attempt=1, retry_policy=RetryPolicy(maximum_attempts=5))
    with pytest.raises(PushError):
        await _checkpoint(push, handle, repos, env=env)

    env.info = dataclasses.replace(env.info, attempt=5)
    result = await _checkpoint(push, handle, repos, env=env)

    assert (result.recorded, result.foreign, result.pushed) == (True, None, {})
    assert result.warning is not None
    assert REPOS[1] in result.warning
    (step,) = await _checkpoint_steps(client, handle.run_id)  # the retry took the first attempt's row over
    assert step["outputs"]["warning"] == result.warning


async def test_a_refused_push_warns_at_once_without_a_retry(
    runner: LocalRunner, reporter: StepReporter, client: httpx.AsyncClient, handle: WorkspaceHandle, repos: list
) -> None:
    clone = Path(handle.repos[REPOS[0]])
    _commit(clone, "one.txt")
    _git("checkout", "-b", "elsewhere", cwd=clone)  # the clone left the run's branch: no retry will push it

    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, attempt=1, retry_policy=RetryPolicy(maximum_attempts=5))
    result = await _checkpoint(PushActivities(runner, None, reporter), handle, repos, env=env)

    assert (result.recorded, result.foreign, result.pushed) == (True, None, {})
    assert result.warning is not None
    assert "not the run's branch" in result.warning
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outputs"]["warning"] == result.warning
