"""
A `Standard` run that leaves a `github` pool for another one, and comes back.

A module of its own: a test that stops a run abandons its activity, which keeps the shared server's clock from moving.
"""

from dataclasses import dataclass
from datetime import timedelta

from fact.core.activity_contract import (
    CANCEL_GITHUB_RUNNER,
    DISPATCH_GITHUB_RUNNER,
    PREPARE_WORKSPACE,
    runner_queue,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.harness_protocol import SESSION_END_OUTPUT
from fact.core.pools import GITHUB_JOB_LIMIT
from fact.core.slot_grants import GrantedPool
from fact.core.types import RunResult, StepResult, WorkspaceHandle, WorkspaceSpec
from fact.sdk.pool_holds import LIMIT_WAIT
from github_runner_harness import ACTIONS_RUN, QUEUE, GitHubPool, names, started
from standard_env import OPTIONS
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.worker import Worker

SPARE_QUEUE = runner_queue("spare")
SPARE = GrantedPool(pool="spare")
ACTIONS = GrantedPool(pool="actions", runner_workflow="fact-runner.yaml")
REFUSED = StepResult(
    outcome=StepOutcome.FAILED_ERROR,
    summary="the usage limit refused the session",
    session_id="s-1",
    outputs={SESSION_END_OUTPUT: "rate_limited"},
)


@dataclass
class OldFirstJob(GitHubPool):
    """The first job reaches its limit `LIMIT_WAIT` after its workspace was prepared; a later one just started."""

    @activity.defn(name=PREPARE_WORKSPACE)
    async def prepare_workspace(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        handle = await super().prepare_workspace(spec)
        if activity.info().task_queue != QUEUE:
            return handle  # a long-lived runner's: no job
        now = await (await time_skipping_env()).get_current_time()
        first = len(self.of(DISPATCH_GITHUB_RUNNER)) == 1
        age = GITHUB_JOB_LIMIT - LIMIT_WAIT if first else timedelta(0)
        return handle.model_copy(update={"job_started_at": now - age})


async def test_a_run_leaving_its_github_pool_cancels_its_job_and_dispatches_a_new_one_when_back() -> None:
    # Refused on the job, it moves to `spare`; refused there, it waits past the old job's limit and goes on in `spare`;
    # refused again, it goes back to the `github` pool.
    fakes = OldFirstJob(implement_script=[REFUSED] * 3, slot_grants=[SPARE, SPARE, SPARE, ACTIONS])
    async with started(fakes, "run-github-leave") as handle:
        assert fakes.client is not None
        async with Worker(fakes.client, task_queue=SPARE_QUEUE, activities=[fakes.prepare_workspace], **OPTIONS):
            result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.SUCCEEDED  # the limit of the job it left ended nothing
    prepared = [q for n, q in fakes.queues if n == PREPARE_WORKSPACE]
    assert prepared == [QUEUE, SPARE_QUEUE, SPARE_QUEUE, QUEUE]
    assert [d.after for d in fakes.of(DISPATCH_GITHUB_RUNNER)] == [0, ACTIONS_RUN]  # never the job it left
    assert [c.actions_run_id for c in fakes.of(CANCEL_GITHUB_RUNNER)] == [ACTIONS_RUN, ACTIONS_RUN + 1]
    called = names(fakes)
    left = called.index(CANCEL_GITHUB_RUNNER)
    assert called[:left].count(PREPARE_WORKSPACE) == 1  # cancelled as it left, before its next workspace
