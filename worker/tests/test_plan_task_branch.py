"""
A planning session on a task a run worked on (`docs/spec/planning-sessions.md`): its work branch is its own.

On `LocalRunner` against a local bare remote whose task branch holds the run's code: the session starts from the
default branch with the task's branch fetched to read, and its commit lands the spec alone, leaving the task's branch.
"""

from pathlib import Path

import pytest
from fact.core.git_inputs import CheckpointInput
from fact.core.plan_inputs import LandPlanInput
from fact.core.tasks import branch_name, planning_branch
from fact.core.types import RepoCheckout, WorkspaceHandle
from fact.worker.activities.push import PushActivities
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from planning_git import REPO, commit, git, handle, head_of, remote, reporter, runner
from temporalio.testing import ActivityEnvironment

TASK = "gh:acme/one#12"
TASK_BRANCH = branch_name(TASK)
WORK_BRANCH = planning_branch(TASK)
__all__ = ["handle", "remote", "reporter", "runner"]  # fixtures


@pytest.fixture
def other(tmp_path: Path, remote: Path) -> Path:
    """Seed `main` with the spec, then push the task's branch holding a run's code."""
    seed = tmp_path / "other"
    git("clone", str(remote), str(seed), cwd=tmp_path)
    commit(seed, "docs/spec/plan.md", "first\n")
    git("push", "origin", "HEAD:main", cwd=seed)
    git("checkout", "-q", "-b", TASK_BRANCH, cwd=seed)
    commit(seed, "core/app.py", "the run's code\n")
    git("push", "origin", f"HEAD:{TASK_BRANCH}", cwd=seed)
    return seed


@pytest.fixture
def repos() -> list[RepoCheckout]:
    return [RepoCheckout(full_name=REPO, default_branch="main", branch=WORK_BRANCH)]


async def test_a_plan_on_a_worked_task_lands_its_spec_alone_and_leaves_the_task_branch(
    runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    clone = Path(handle.repos[REPO])
    task_head = head_of(remote, TASK_BRANCH)
    assert git("show", f"origin/{TASK_BRANCH}:core/app.py", cwd=clone) == "the run's code"  # fetched, to read
    assert not (clone / "core" / "app.py").exists()  # the session starts from the default branch
    commit(clone, "docs/spec/plan.md", "first\nthe decision\n")
    push = PushActivities(runner, None, reporter)
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos, planning=True)
    await ActivityEnvironment().run(push.checkpoint, spec)

    landed = await ActivityEnvironment().run(
        push.land_plan, LandPlanInput(run_id=handle.run_id, handle=handle, repos=repos)
    )

    assert landed.branches == {REPO: WORK_BRANCH}
    assert git("diff", "--name-only", f"main...{WORK_BRANCH}", cwd=remote) == "docs/spec/plan.md"  # the PR's files
    assert head_of(remote, TASK_BRANCH) == task_head
