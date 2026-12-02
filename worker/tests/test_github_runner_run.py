"""A `Standard` run on a `github` pool: its job is dispatched once before its workspace, and cancelled at its end."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fact.core.activity_contract import (
    CANCEL_GITHUB_RUNNER,
    DISPATCH_GITHUB_RUNNER,
    PREPARE_WORKSPACE,
    RECORD_RUN_FINISHED,
    TEARDOWN_WORKSPACE,
    CancelGitHubRunnerInput,
    DispatchGitHubRunnerInput,
    github_runner_queue,
)
from fact.core.enums import RunOutcome
from fact.core.types import RunInput, RunResult
from gate_harness import open_gate
from standard_env import OPTIONS, WORKFLOW_QUEUE
from standard_harness import STANDARD, FakeActivities, finished, workers
from standard_inputs import REPO, run_input
from standard_question_fakes import blocked
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle
from temporalio.worker import Worker

ACTIONS_RUN = 9001
QUEUE = github_runner_queue("run-1")


@dataclass
class GitHubPool(FakeActivities):
    """The control zone's dispatch and cancel of the run's job; `in_flight` holds the dispatch until it is cancelled."""

    in_flight: asyncio.Event | None = None

    @activity.defn(name=DISPATCH_GITHUB_RUNNER)
    async def dispatch_github_runner(self, spec: DispatchGitHubRunnerInput) -> int:
        self._call(DISPATCH_GITHUB_RUNNER, spec)
        if self.in_flight is not None:
            self.in_flight.set()
            while True:  # until the stop cancels it, at a heartbeat
                activity.heartbeat()
                await asyncio.sleep(0.05)
        return ACTIONS_RUN

    @activity.defn(name=CANCEL_GITHUB_RUNNER)
    async def cancel_github_runner(self, spec: CancelGitHubRunnerInput) -> None:
        self._call(CANCEL_GITHUB_RUNNER, spec)


def _github_run() -> RunInput:
    return run_input().model_copy(update={"runner_pool": "actions", "runner_workflow": "fact-runner.yaml"})


@asynccontextmanager
async def _started(fakes: GitHubPool, workflow_id: str) -> AsyncIterator[WorkflowHandle]:
    env = await time_skipping_env()
    real = [fakes.dispatch_github_runner, fakes.cancel_github_runner]
    async with (
        workers(env.client, fakes, STANDARD, real),
        Worker(env.client, task_queue=QUEUE, activities=[fakes.prepare_workspace], **OPTIONS),  # the job alone
    ):
        fakes.client = env.client
        yield await env.client.start_workflow(
            STANDARD.run, _github_run(), id=workflow_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )


def _names(fakes: GitHubPool) -> list[str]:
    return [n for n, _ in fakes.calls]


async def test_the_runs_job_is_dispatched_once_before_its_workspace_and_cancelled_at_its_end() -> None:
    fakes = GitHubPool()
    async with _started(fakes, "run-github") as handle:
        result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.SUCCEEDED
    (dispatch,) = fakes.of(DISPATCH_GITHUB_RUNNER)
    assert dispatch == DispatchGitHubRunnerInput(
        run_id="run-1", repository=REPO, ref="main", workflow="fact-runner.yaml"
    )
    names = _names(fakes)
    assert names.index(DISPATCH_GITHUB_RUNNER) < names.index(PREPARE_WORKSPACE)
    assert {q for n, q in fakes.queues if n == PREPARE_WORKSPACE} == {QUEUE}
    assert fakes.of(CANCEL_GITHUB_RUNNER) == [
        CancelGitHubRunnerInput(
            run_id="run-1", repository=REPO, actions_run_id=ACTIONS_RUN, workflow="fact-runner.yaml"
        )
    ]
    assert names.index(RECORD_RUN_FINISHED) < names.index(CANCEL_GITHUB_RUNNER)
    assert TEARDOWN_WORKSPACE not in names[names.index(RECORD_RUN_FINISHED) :]  # the job's VM goes with it


async def test_a_stopped_run_cancels_its_job() -> None:
    fakes = GitHubPool(implement_script=[blocked("v1 or v2?")], gate_decisions=None)
    async with _started(fakes, "run-github-stop") as handle:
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
    async with _started(fakes, "run-github-stop-dispatching") as handle:
        await asyncio.wait_for(fakes.in_flight.wait(), 10)
        await handle.cancel(reason="restart")
        result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.STOPPED
    (cancel,) = fakes.of(CANCEL_GITHUB_RUNNER)
    assert (cancel.actions_run_id, cancel.workflow) == (None, "fact-runner.yaml")  # looked up by its name
