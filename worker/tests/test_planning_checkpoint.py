"""
A planning run's `checkpoint` on `LocalRunner` against a local bare remote: it pushes the work branch, never `main`.

It commits what the clone holds and records what the branch changes against `main`, each file with its diff.
A branch taken over or a held secret stops for a person; any other failure is retried, then a warning on the step.
"""

import dataclasses
import shutil
from pathlib import Path

import httpx
import pytest
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker import large_files
from fact.worker.activities.push import PushActivities
from fact.worker.push_errors import PushError
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from fact.worker.runners.workspace_files import make_writable_and_retry
from planning_git import BRANCH, REPO, commit, git, handle, head_of, other, remote, reporter, repos, runner
from temporalio.common import RetryPolicy
from temporalio.testing import ActivityEnvironment

__all__ = ["handle", "other", "remote", "reporter", "repos", "runner"]  # fixtures


async def _checkpoint(  # noqa: PLR0913 - the activity's input, spelled out
    push: PushActivities,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    attempt: int = 1,
    pushed: tuple = (),
    *,
    env: ActivityEnvironment | None = None,
) -> CheckpointResult:
    spec = CheckpointInput(
        run_id=handle.run_id, handle=handle, repos=repos, attempt=attempt, planning=True, pushed_heads=list(pushed)
    )
    return await (env or ActivityEnvironment()).run(push.checkpoint, spec)


async def _checkpoint_steps(client: httpx.AsyncClient, run_id: str) -> list[dict]:
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    return [s for s in steps if s["stage_id"] == "checkpoint"]


async def test_pushes_the_work_branch_with_what_it_changes_and_never_the_default_branch(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
) -> None:
    main = head_of(remote, "main")
    clone = Path(handle.repos[REPO])
    commit(clone, "docs/spec/plan.md", "first\nsecond\n")
    commit(clone, "core/app.py", "print()\n")  # outside the planning paths: refused only at the commit
    (clone / "tasks").mkdir()
    (clone / "tasks" / "backlog.md").write_text("an idea\n", encoding="utf-8")  # left uncommitted: committed too
    push = PushActivities(runner, None, reporter)

    result = await _checkpoint(push, handle, repos)

    pushed = head_of(remote, BRANCH)
    assert result == CheckpointResult(pushed={REPO: pushed}, recorded=True, heads={REPO: pushed}, work_files=3)
    assert head_of(remote, "main") == main
    assert git("show", f"{BRANCH}:tasks/backlog.md", cwd=remote) == "an idea"
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outcome"] == "passed"
    changes = {c["path"]: c for c in step["outputs"]["changes"]}  # what the planning view's Spec tab shows
    assert sorted(changes) == ["core/app.py", "docs/spec/plan.md", "tasks/backlog.md"]
    assert (changes["docs/spec/plan.md"]["repo"], changes["docs/spec/plan.md"]["status"]) == (REPO, "M")
    assert "+second" in changes["docs/spec/plan.md"]["diff"]
    assert "-first" not in changes["docs/spec/plan.md"]["diff"]
    assert changes["tasks/backlog.md"]["status"] == "A"
    again = await _checkpoint(push, handle, repos, 2, tuple(result.pushed.values()))
    assert again == CheckpointResult(heads={REPO: pushed})  # nothing to push: the head the turn compares


async def test_a_file_too_large_for_github_is_left_in_the_clone_and_does_not_make_it_dirty(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(large_files, "MAX_FILE_BYTES", 16)
    clone = Path(handle.repos[REPO])
    commit(clone, "docs/spec/plan.md", "planned\n")
    (clone / "core.1").write_bytes(b"\0" * 32)

    result = await _checkpoint(PushActivities(runner, None, reporter), handle, repos)

    assert result.dirty == []
    assert head_of(remote, BRANCH) == result.pushed[REPO]
    assert git("ls-tree", "--name-only", BRANCH, cwd=remote).splitlines() == ["docs"]
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert "core.1" in step["outputs"]["warning"]


async def test_a_session_limited_to_paths_that_changed_another_is_restored_and_pushes_nothing(
    runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    clone = Path(handle.repos[REPO])
    start = git("rev-parse", "HEAD", cwd=clone)
    commit(clone, ".fact/project.yaml", "fact: '>=0.36'\n")
    (clone / "app.py").write_text("print()\n", encoding="utf-8")  # this session's turns may change `.fact/**` only
    spec = CheckpointInput(
        run_id=handle.run_id,
        handle=handle,
        repos=repos,
        planning=True,
        allowed_paths=[".fact/**"],
        since={REPO: start},
    )

    result = await ActivityEnvironment().run(PushActivities(runner, None, reporter).checkpoint, spec)

    assert result.outside == {REPO: ["app.py"]}
    assert result.pushed == {}
    assert git("rev-parse", "HEAD", cwd=clone) == start  # the turn's `.fact/` commit goes too
    assert not (clone / "app.py").exists()
    assert git("ls-remote", "--heads", str(remote), BRANCH, cwd=clone) == ""


async def test_a_work_branch_taken_over_stops_for_a_person_and_is_never_forced_over(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    other: Path,
) -> None:
    git("checkout", "-b", BRANCH, cwd=other)
    theirs = commit(other, "theirs.md")
    git("push", "origin", BRANCH, cwd=other)
    ours = commit(Path(handle.repos[REPO]), "ours.md")

    result = await _checkpoint(PushActivities(runner, None, reporter), handle, repos)

    assert result.foreign is not None
    assert theirs in result.foreign
    assert result == CheckpointResult(recorded=True, foreign=result.foreign, heads={REPO: ours})
    assert head_of(remote, BRANCH) == theirs
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outcome"] == "needs_human"
    assert step["outputs"] == {"pushed": {}, "foreign": result.foreign}


async def test_a_work_branch_holding_a_held_secret_is_not_pushed_and_stops_for_a_person(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
) -> None:
    value = "made-up-value-" * 3
    ours = commit(Path(handle.repos[REPO]), "docs/note.md", f"{value}\n")
    push = PushActivities(runner, None, reporter, held=lambda: {"Example token": value})

    result = await _checkpoint(push, handle, repos)

    assert result.secret is not None
    assert "docs/note.md, line 1: Example token" in result.secret
    assert value not in result.secret
    assert result == CheckpointResult(recorded=True, secret=result.secret, heads={REPO: ours})
    assert head_of(remote, BRANCH) is None
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outcome"] == "needs_human"
    assert step["outputs"] == {"pushed": {}, "secret": result.secret}


async def test_another_push_failure_retries_then_warns_on_the_last_attempt(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
) -> None:
    push = PushActivities(runner, None, reporter)
    ours = commit(Path(handle.repos[REPO]), "ours.md")
    shutil.rmtree(remote, onexc=make_writable_and_retry)  # the remote is gone

    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, attempt=1, retry_policy=RetryPolicy(maximum_attempts=5))
    with pytest.raises(PushError):
        await _checkpoint(push, handle, repos, env=env)

    env.info = dataclasses.replace(env.info, attempt=5)
    result = await _checkpoint(push, handle, repos, env=env)

    assert result.warning is not None
    assert result == CheckpointResult(recorded=True, warning=result.warning, heads={REPO: ours})
    (step,) = await _checkpoint_steps(client, handle.run_id)
    assert step["outcome"] == "failed_error"
    assert step["outputs"] == {"warning": result.warning, "error": result.warning}
