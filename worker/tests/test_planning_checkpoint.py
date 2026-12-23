"""
A planning run's `checkpoint` on `LocalRunner` against a local bare remote: it pushes the work branch, never `main`.

It commits what the clone holds and records what the branch changes against `main`, each file with its diff.
"""

from pathlib import Path

import httpx
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker.activities.push import PushActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from planning_git import BRANCH, REPO, commit, git, handle, head_of, other, remote, reporter, repos, runner
from temporalio.testing import ActivityEnvironment

__all__ = ["handle", "other", "remote", "reporter", "repos", "runner"]  # fixtures


async def _checkpoint(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], attempt: int = 1, pushed: tuple = ()
) -> CheckpointResult:
    spec = CheckpointInput(
        run_id=handle.run_id, handle=handle, repos=repos, attempt=attempt, planning=True, pushed_heads=list(pushed)
    )
    return await ActivityEnvironment().run(push.checkpoint, spec)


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


async def test_a_session_limited_to_paths_that_changed_another_is_restored_and_pushes_nothing(
    runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    clone = Path(handle.repos[REPO])
    start = git("rev-parse", "HEAD", cwd=clone)
    commit(clone, ".fact/project.yaml", "fact: '~0.28'\n")
    (clone / "app.py").write_text("print()\n", encoding="utf-8")  # AI edit's turns may change `.fact/**` only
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
