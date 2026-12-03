"""
A planning session's commit, `land_plan`, on `LocalRunner` against a local bare remote: the work branch lands on `main`.

Only under the planning paths, as one commit on top of `main`; a concurrent push is merged over, a conflicting one leaves
the merge to the agent, whose resolved branch the next checkpoint pushes fast-forward; landing again is a no-op. Nothing
is ever forced.
"""

from pathlib import Path

import httpx
from fact.core.activity_contract import CheckpointInput, CheckpointResult, LandPlanInput, LandPlanResult
from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker.activities.push import PushActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from planning_git import (
    BRANCH,
    PATHS,
    REPO,
    before_first_push,
    commit,
    git,
    handle,
    head_of,
    other,
    remote,
    reporter,
    repos,
    runner,
)
from temporalio.testing import ActivityEnvironment

__all__ = ["handle", "other", "remote", "reporter", "repos", "runner"]  # fixtures


async def _land(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], attempt: int = 1
) -> LandPlanResult:
    spec = LandPlanInput(
        run_id=handle.run_id, handle=handle, repos=repos, planning_paths=PATHS, attempt=attempt, task_key="fact:x/1"
    )
    return await ActivityEnvironment().run(push.land_plan, spec)


async def _checkpoint(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], pushed: list[str]
) -> CheckpointResult:
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos, planning=True, pushed_heads=pushed)
    return await ActivityEnvironment().run(push.checkpoint, spec)


async def _land_steps(client: httpx.AsyncClient, run_id: str) -> list[dict]:
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    return [s for s in steps if s["stage_id"] == "land"]


async def test_lands_the_work_branch_on_main_deletes_it_and_lands_nothing_twice(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
) -> None:
    clone = Path(handle.repos[REPO])
    commit(clone, "docs/spec/plan.md", "first\nsecond\n")
    push = PushActivities(runner, None, reporter)
    checkpoint = await _checkpoint(push, handle, repos, [])
    assert head_of(remote, BRANCH) is not None
    (clone / "tasks").mkdir()
    (clone / "tasks" / "backlog.md").write_text("an idea\n", encoding="utf-8")  # left uncommitted: committed too

    result = await _land(push, handle, repos)
    again = await _land(push, handle, repos, 2)  # a commit retried after the tracker failed

    assert result == LandPlanResult(landed={REPO: head_of(remote, "main")})
    assert git("log", "-1", "--format=%s", "main", cwd=remote) == "docs: plan fact:x/1"
    assert git("show", "main:docs/spec/plan.md", cwd=remote) == "first\nsecond"
    assert git("show", "main:tasks/backlog.md", cwd=remote) == "an idea"
    assert head_of(remote, BRANCH) is None  # the work branch is gone
    assert again == LandPlanResult()
    assert [s["outcome"] for s in await _land_steps(client, handle.run_id)] == ["passed", "passed"]
    assert checkpoint.pushed


async def test_a_change_outside_the_planning_paths_fails_naming_it_and_pushes_nothing(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
) -> None:
    before = head_of(remote, "main")
    clone = Path(handle.repos[REPO])
    commit(clone, "docs/spec/plan.md", "first\nsecond\n")
    commit(clone, "core/src/app.py", "print()\n")

    result = await _land(PushActivities(runner, None, reporter), handle, repos)

    assert (result.landed, result.refused) == ({}, {REPO: ["core/src/app.py"]})
    assert result.problem is not None
    assert "core/src/app.py" in result.problem
    assert head_of(remote, "main") == before
    (step,) = await _land_steps(client, handle.run_id)
    assert step["outcome"] == "failed_error"


async def test_a_reverted_change_outside_the_planning_paths_lands_the_net_change(
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
) -> None:
    clone = Path(handle.repos[REPO])
    commit(clone, "core/src/app.py", "print()\n")
    commit(clone, "docs/spec/plan.md", "first\nsecond\n")
    git("rm", "-q", "core/src/app.py", cwd=clone)  # undone in a new commit, history kept
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "undo", cwd=clone)

    result = await _land(PushActivities(runner, None, reporter), handle, repos)

    assert (result.landed, result.refused) == ({REPO: head_of(remote, "main")}, {})
    assert git("diff", "--name-only", "main~1", "main", cwd=remote) == "docs/spec/plan.md"


async def test_a_concurrent_push_is_merged_over_and_one_commit_lands(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    other: Path,
) -> None:
    clone = Path(handle.repos[REPO])
    commit(clone, "docs/spec/plan.md", "first\nsecond\n")

    def push_meanwhile() -> None:
        commit(other, "tasks/backlog.md")
        git("push", "origin", "HEAD:main", cwd=other)

    before_first_push(runner, push_meanwhile)

    result = await _land(PushActivities(runner, None, reporter), handle, repos)

    landed = head_of(remote, "main")
    assert result.landed == {REPO: landed}
    assert git("log", "-1", "--format=%P", "main", cwd=remote) == git("rev-parse", "HEAD", cwd=other)  # one parent
    assert git("rev-parse", "HEAD", cwd=clone) == landed  # the local work branch moved to it
    assert git("show", "main:docs/spec/plan.md", cwd=remote) == "first\nsecond"
    assert git("show", "main:tasks/backlog.md", cwd=remote) == "tasks/backlog.md"


async def test_a_conflict_is_left_as_a_merge_whose_resolution_is_pushed_fast_forward(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    other: Path,
) -> None:
    clone = Path(handle.repos[REPO])
    commit(clone, "docs/spec/plan.md", "first\nours\n")
    push = PushActivities(runner, None, reporter)
    pushed = list((await _checkpoint(push, handle, repos, [])).pushed.values())
    commit(other, "docs/spec/plan.md", "first\ntheirs\n")
    git("push", "origin", "HEAD:main", cwd=other)
    theirs = head_of(remote, "main")

    result = await _land(push, handle, repos)

    assert result.conflict == {REPO: ["docs/spec/plan.md"]}
    assert head_of(remote, "main") == theirs
    assert git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=clone) == theirs  # left for the agent
    stopped = await _checkpoint(push, handle, repos, pushed)
    assert stopped.conflict is not None
    assert stopped.pushed == {}

    (clone / "docs/spec/plan.md").write_text("first\ntheirs\nours\n", encoding="utf-8")  # the agent resolves it
    git("add", ".", cwd=clone)
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "--no-edit", cwd=clone)
    resolved = await _checkpoint(push, handle, repos, pushed)

    assert resolved.foreign is None
    assert resolved.pushed == {REPO: head_of(remote, BRANCH)}
    git("merge-base", "--is-ancestor", pushed[0], resolved.pushed[REPO], cwd=remote)  # fast-forward, nothing forced
    landed = await _land(push, handle, repos, 2)
    assert landed.landed == {REPO: head_of(remote, "main")}
    assert git("log", "-1", "--format=%P", "main", cwd=remote) == theirs  # one commit, on the previous head only
    assert git("show", "main:docs/spec/plan.md", cwd=remote) == "first\ntheirs\nours"
