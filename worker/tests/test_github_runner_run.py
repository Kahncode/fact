"""
A `Standard` run on a `github` pool: its job is dispatched once, and cancelled at its end; the job's time limit.

Near the job's limit the run starts no step, and a step running at the limit is cancelled.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta

from fact.core.activity_contract import (
    AGENT_STEP,
    CANCEL_GITHUB_RUNNER,
    CHECKPOINT,
    DISPATCH_GITHUB_RUNNER,
    NOTIFY,
    PREPARE_WORKSPACE,
    RECORD_RUN_FINISHED,
    SHELL_STEP,
    TEARDOWN_WORKSPACE,
    AgentStepInput,
    CancelGitHubRunnerInput,
    DispatchGitHubRunnerInput,
    github_runner_queue,
)
from fact.core.enums import RunOutcome
from fact.core.pools import GITHUB_JOB_LIMIT
from fact.core.types import RunInput, RunResult, StepResult, WorkspaceHandle, WorkspaceSpec
from fact.sdk.github_runner import JOB_LIMIT_REACHED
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
    """
    The control zone's dispatch and cancel of the run's job; `in_flight` holds the dispatch until it is cancelled.

    `job_started_at` is the job's start its workspace handles carry; `implement_for` how long (real time) the implement
    session runs, None: until it is cancelled.
    """

    in_flight: asyncio.Event | None = None
    job_started_at: datetime | None = None
    implement_for: float | None = 0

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

    @activity.defn(name=PREPARE_WORKSPACE)
    async def prepare_workspace(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        handle = await super().prepare_workspace(spec)
        return handle.model_copy(update={"job_started_at": self.job_started_at})

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if spec.prompt_name == "implement" and self.implement_for != 0:
            loop = asyncio.get_running_loop()
            end = None if self.implement_for is None else loop.time() + self.implement_for
            while end is None or loop.time() < end:  # until then, or until cancelled at a heartbeat
                activity.heartbeat()
                await asyncio.sleep(0.05)
        return await super().agent_step(spec)


def _github_run(**update: object) -> RunInput:
    return run_input().model_copy(update={"runner_pool": "actions", "runner_workflow": "fact-runner.yaml", **update})


@asynccontextmanager
async def _started(fakes: GitHubPool, workflow_id: str, run: RunInput | None = None) -> AsyncIterator[WorkflowHandle]:
    env = await time_skipping_env()
    real = [fakes.dispatch_github_runner, fakes.cancel_github_runner, fakes.agent_step]
    async with (
        workers(env.client, fakes, STANDARD, real),
        Worker(env.client, task_queue=QUEUE, activities=[fakes.prepare_workspace], **OPTIONS),  # the job alone
    ):
        fakes.client = env.client
        yield await env.client.start_workflow(
            STANDARD.run, run or _github_run(), id=workflow_id, task_queue=WORKFLOW_QUEUE, result_type=RunResult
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


async def _job_started(limit_in: timedelta) -> datetime:
    """Return a job start that puts the job's limit `limit_in` from the server's time (which earlier tests skipped)."""
    env = await time_skipping_env()
    return await env.get_current_time() + limit_in - GITHUB_JOB_LIMIT


def _ended_at_job_limit(fakes: GitHubPool, result: RunResult) -> None:
    assert (result.outcome, result.summary) == (RunOutcome.NEEDS_HUMAN, JOB_LIMIT_REACHED)
    assert finished(fakes) == RunOutcome.NEEDS_HUMAN
    assert any(JOB_LIMIT_REACHED in n.body for n in fakes.of(NOTIFY))
    assert fakes.of(CANCEL_GITHUB_RUNNER)


async def test_a_step_that_would_start_past_the_jobs_deadline_is_not_started() -> None:
    margin = timedelta(minutes=30)  # the default: the deadline is 2 s away, during implement
    fakes = GitHubPool(job_started_at=await _job_started(margin + timedelta(seconds=2)), implement_for=3)
    async with _started(fakes, "run-github-deadline", _github_run(job_deadline_margin=margin)) as handle:
        result: RunResult = await handle.result()

    _ended_at_job_limit(fakes, result)
    names = _names(fakes)
    assert names.index(CHECKPOINT) > names.index(AGENT_STEP)  # implement, started in time, finished and pushed
    assert [s.stage_id for s in fakes.of(SHELL_STEP)] == ["setup"]  # the checks after it never started
    assert [s.prompt_name for s in fakes.of(AGENT_STEP)] == ["implement"]


async def test_a_step_running_at_the_jobs_limit_is_cancelled_and_the_branch_keeps_what_was_pushed() -> None:
    started = await _job_started(timedelta(seconds=3))
    fakes = GitHubPool(job_started_at=started, implement_for=None)  # implement runs until cancelled
    run = _github_run(job_deadline_margin=timedelta(seconds=1))
    async with _started(fakes, "run-github-limit", run) as handle:
        result: RunResult = await handle.result()

    _ended_at_job_limit(fakes, result)
    names = _names(fakes)
    assert CHECKPOINT not in names  # nothing polls the job's queue any more: no push, the branch keeps its commits
    assert TEARDOWN_WORKSPACE not in names
