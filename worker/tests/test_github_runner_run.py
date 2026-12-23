"""A `Standard` run on a `github` pool: its job is dispatched once before its workspace, and cancelled at its end."""

import asyncio

from fact.core.activity_contract import (
    CANCEL_GITHUB_RUNNER,
    DISPATCH_GITHUB_RUNNER,
    PREPARE_WORKSPACE,
    RECORD_RUN_FINISHED,
    TEARDOWN_WORKSPACE,
)
from fact.core.enums import RunOutcome
from fact.core.gates import SLOT_GRANTED
from fact.core.github_runner_inputs import CancelGitHubRunnerInput, DispatchGitHubRunnerInput
from fact.core.slot_grants import GrantedPool
from fact.core.types import RunResult
from fact.sdk.slots import WAITING_FOR_SLOT
from gate_harness import open_gate, until_status
from github_runner_harness import ACTIONS_RUN, QUEUE, GitHubPool, github_run, names, started
from standard_harness import finished
from standard_inputs import REPO
from standard_question_fakes import blocked


async def test_the_runs_job_is_dispatched_once_before_its_workspace_and_cancelled_at_its_end() -> None:
    fakes = GitHubPool()
    async with started(fakes, "run-github") as handle:
        result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.SUCCEEDED
    (dispatch,) = fakes.of(DISPATCH_GITHUB_RUNNER)
    assert dispatch == DispatchGitHubRunnerInput(
        run_id="run-1", repository=REPO, ref="main", workflow="fact-runner.yaml"
    )
    called = names(fakes)
    assert called.index(DISPATCH_GITHUB_RUNNER) < called.index(PREPARE_WORKSPACE)
    assert {q for n, q in fakes.queues if n == PREPARE_WORKSPACE} == {QUEUE}
    assert fakes.of(CANCEL_GITHUB_RUNNER) == [
        CancelGitHubRunnerInput(
            run_id="run-1", repository=REPO, actions_run_id=ACTIONS_RUN, workflow="fact-runner.yaml"
        )
    ]
    assert called.index(RECORD_RUN_FINISHED) < called.index(CANCEL_GITHUB_RUNNER)
    assert TEARDOWN_WORKSPACE not in called[called.index(RECORD_RUN_FINISHED) :]  # the job's VM goes with it


async def test_a_restart_dispatches_its_job_only_once_it_has_a_slot() -> None:
    fakes = GitHubPool(slot_free=False)
    async with started(fakes, "run-github-restart", github_run(starts_without_slot=True)) as handle:
        await until_status(handle, lambda s: s.waiting == WAITING_FOR_SLOT, idle=True)
        assert fakes.of(DISPATCH_GITHUB_RUNNER) == []
        await handle.signal(SLOT_GRANTED, GrantedPool(pool="actions", runner_workflow="fact-runner.yaml"))
        result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.SUCCEEDED
    assert len(fakes.of(DISPATCH_GITHUB_RUNNER)) == 1


async def test_a_stopped_run_cancels_its_job() -> None:
    fakes = GitHubPool(implement_script=[blocked("v1 or v2?")], gate_decisions=None)
    async with started(fakes, "run-github-stop") as handle:
        await open_gate(handle)
        await handle.cancel(reason="restart")
        result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.STOPPED
    assert finished(fakes) == RunOutcome.STOPPED
    assert len(fakes.of(DISPATCH_GITHUB_RUNNER)) == 1
    (cancel,) = fakes.of(CANCEL_GITHUB_RUNNER)
    assert cancel.actions_run_id == ACTIONS_RUN


async def test_a_run_stopped_while_dispatching_still_cancels_the_job_the_dispatch_may_have_created() -> None:
    fakes = GitHubPool(in_flight=asyncio.Event())
    async with started(fakes, "run-github-stop-dispatching") as handle:
        await asyncio.wait_for(fakes.in_flight.wait(), 10)
        await handle.cancel(reason="restart")
        result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.STOPPED
    (cancel,) = fakes.of(CANCEL_GITHUB_RUNNER)
    assert (cancel.actions_run_id, cancel.workflow) == (None, "fact-runner.yaml")  # looked up by its name
