"""A push GitHub refuses for a file over its size limit (`GH001`): one attempt, and each file named with its size."""

import dataclasses
from pathlib import Path

import httpx
import pytest
from fact.core.git_inputs import CheckpointInput, PushBranchInput
from fact.core.plan_inputs import LandPlanInput
from fact.core.types import SUMMARY_MAX_BYTES, RepoCheckout, WorkspaceHandle
from fact.worker.activities.push import PushActivities
from fact.worker.push_errors import PushError
from fact.worker.reporting import StepReporter
from fact.worker.runners import LocalRunner
from github_refusals import LARGE, TOO_LARGE, WARNED, pushes, refuse_pushes
from planning_git import BRANCH, REPO, commit, handle, other, remote, reporter, repos, runner
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

__all__ = ["handle", "other", "remote", "reporter", "repos", "runner"]  # fixtures


@pytest.fixture
def push(runner: LocalRunner, reporter: StepReporter, handle: WorkspaceHandle) -> PushActivities:
    commit(Path(handle.repos[REPO]), "docs/note.md")
    return PushActivities(runner, None, reporter)


def _first_of_five() -> ActivityEnvironment:
    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, attempt=1, retry_policy=RetryPolicy(maximum_attempts=5))
    return env


@pytest.mark.parametrize("planning", [False, True])
async def test_a_checkpoint_reports_the_files_at_its_first_attempt(  # noqa: PLR0913, PLR0917
    push: PushActivities,
    handle: WorkspaceHandle,
    repos: list[RepoCheckout],
    remote: Path,
    client: httpx.AsyncClient,
    planning: bool,  # noqa: FBT001 - parametrized
) -> None:
    refuse_pushes(remote, TOO_LARGE)
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos, planning=planning)

    result = await _first_of_five().run(push.checkpoint, spec)

    assert result.too_large is not None
    for named in (REPO, "data/big one.bin (2355.20 MB)", "b.zip (120.50 MB)", "limit of 100.00 MB"):
        assert named in result.too_large
    assert (result.pushed, result.recorded, result.warning) == ({}, True, None)
    assert pushes(remote) == 1
    steps = (await client.get(f"/api/v1/runs/{handle.run_id}")).json()["steps"]
    (step,) = [s for s in steps if s["stage_id"] == "checkpoint"]
    assert (step["outcome"], step["outputs"]["warning"]) == ("failed_error", result.too_large)


async def test_a_push_that_only_warns_of_a_large_file_is_retried(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    refuse_pushes(remote, WARNED)
    spec = CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos)

    with pytest.raises(PushError, match="GH006"):  # raised, so the activity's policy tries it again
        await _first_of_five().run(push.checkpoint, spec)


async def test_the_pr_push_fails_for_good(push: PushActivities, handle: WorkspaceHandle, remote: Path) -> None:
    refuse_pushes(remote, TOO_LARGE)
    spec = PushBranchInput(run_id=handle.run_id, handle=handle, repo=REPO, branch=BRANCH, default_branch="main")

    with pytest.raises(ApplicationError, match="data/big one") as refused:
        await ActivityEnvironment().run(push.push_branch, spec)

    assert refused.value.non_retryable


async def test_a_plans_commit_stops_naming_the_file(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    refuse_pushes(remote, TOO_LARGE)

    result = await _first_of_five().run(push.land_plan, LandPlanInput(run_id=handle.run_id, handle=handle, repos=repos))

    assert "data/big one.bin (2355.20 MB)" in (result.problem or "")
    assert result.pushed == {}


async def test_many_files_still_fit_a_runs_summary(
    push: PushActivities, handle: WorkspaceHandle, repos: list[RepoCheckout], remote: Path
) -> None:
    refuse_pushes(remote, [TOO_LARGE[2].replace(LARGE, f"data/{n}/{LARGE}") for n in range(200)])

    result = await _first_of_five().run(
        push.checkpoint, CheckpointInput(run_id=handle.run_id, handle=handle, repos=repos)
    )

    assert result.too_large is not None
    assert len(result.too_large.encode()) < SUMMARY_MAX_BYTES - 300  # room for what the run's end adds
    assert "Do not commit such a file" in result.too_large
