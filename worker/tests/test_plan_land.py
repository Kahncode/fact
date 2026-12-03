"""
A planning session's commit, `land_plan`, on `LocalRunner` against a local bare remote: the work branch is pushed for its PR.

The default branch is merged into it and it is pushed fast-forward; `main` is never pushed. A conflict leaves the merge
to the agent, whose resolved branch the next checkpoint pushes fast-forward; work that adds nothing deletes the work
branch and pushes nothing. Nothing is ever forced.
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
    REPO,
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
    spec = LandPlanInput(run_id=handle.run_id, handle=handle, repos=repos, attempt=attempt)
    return await ActivityEnvironment().run(push.land_plan, spec)


async def _checkpoint(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], pushed: list[str]
) -> CheckpointResult:
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos, planning=True, pushed_heads=pushed)
    return await ActivityEnvironment().run(push.checkpoint, spec)


async def _land_steps(client: httpx.AsyncClient, run_id: str) -> list[dict]:
    steps = (await client.get(f"/api/v1/runs/{run_id}")).json()["steps"]
    return [s for s in steps if s["stage_id"] == "land"]


async def test_merges_main_into_the_work_branch_and_pushes_it_never_main(  # noqa: PLR0913, PLR0917
    runner: LocalRunner,
    reporter: StepReporter,
    client: httpx.AsyncClient,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    other: Path,
) -> None:
    clone = Path(handle.repos[REPO])
    commit(clone, "docs/spec/plan.md", "first\nsecond\n")
    (clone / "tasks").mkdir()
    (clone / "tasks" / "backlog.md").write_text("an idea\n", encoding="utf-8")  # left uncommitted: committed too
    commit(other, "README.md")  # main moved on meanwhile
    git("push", "origin", "HEAD:main", cwd=other)
    theirs = head_of(remote, "main")

    result = await _land(PushActivities(runner, None, reporter), handle, repos)

    pushed = head_of(remote, BRANCH)
    assert result == LandPlanResult(pushed={REPO: pushed}, branches={REPO: BRANCH})
    assert head_of(remote, "main") == theirs  # fact never pushes the default branch
    git("merge-base", "--is-ancestor", theirs, BRANCH, cwd=remote)  # main merged in, for a PR that merges cleanly
    assert git("show", f"{BRANCH}:tasks/backlog.md", cwd=remote) == "an idea"
    assert [s["outcome"] for s in await _land_steps(client, handle.run_id)] == ["passed"]


async def test_work_that_adds_nothing_pushes_nothing_and_deletes_the_work_branch(
    runner: LocalRunner,
    reporter: StepReporter,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
) -> None:
    clone = Path(handle.repos[REPO])
    commit(clone, "docs/spec/notes.md", "draft\n")
    push = PushActivities(runner, None, reporter)
    await _checkpoint(push, handle, repos, [])
    assert head_of(remote, BRANCH) is not None
    git("rm", "-q", "docs/spec/notes.md", cwd=clone)  # undone: the plan adds nothing in the end
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "undo", cwd=clone)
    before = head_of(remote, "main")

    result = await _land(push, handle, repos)

    assert result == LandPlanResult()
    assert head_of(remote, BRANCH) is None
    assert head_of(remote, "main") == before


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
    assert result.pushed == {}
    assert head_of(remote, BRANCH) == pushed[0]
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
    assert landed.pushed == {REPO: head_of(remote, BRANCH)}
    assert head_of(remote, "main") == theirs
    assert git("show", f"{BRANCH}:docs/spec/plan.md", cwd=remote) == "first\ntheirs\nours"
