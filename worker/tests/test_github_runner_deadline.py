"""
A `Standard` run on a `github` pool near its job's time limit, on the server's clock alone.

Near the job's limit the run starts no step, and a step running at the limit (a checkpoint included) is cancelled.
A module of its own: a test that stops a run abandons its activity, which keeps the shared server's clock from moving.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    CANCEL_GITHUB_RUNNER,
    CHECKPOINT,
    NOTIFY,
    PREPARE_WORKSPACE,
    SHELL_STEP,
    TEARDOWN_WORKSPACE,
    AgentStepInput,
    CheckpointInput,
    CheckpointResult,
)
from fact.core.enums import RunOutcome
from fact.core.pools import GITHUB_JOB_LIMIT
from fact.core.types import RunResult, StepResult, WorkspaceHandle, WorkspaceSpec
from fact.sdk.github_runner import JOB_LIMIT_REACHED
from github_runner_harness import GitHubPool, github_run, names, started
from standard_harness import finished
from temporal_env import time_skipping_env
from temporalio import activity

DEADLINE_IN = timedelta(minutes=1)  # from the workspace's preparation to the job's deadline: time to reach the step


@dataclass
class JobClock(GitHubPool):
    """
    The job's deadline: `DEADLINE_IN` after its workspace was prepared, `margin` before its limit, on the server's clock.

    Only the steps move the clock: a step named in `skip_to` (an agent step's prompt, or `checkpoint`) moves the clock, at its start, to that offset
    from the deadline, under the heartbeat timeout; one in `block` then runs until the run cancels it, noted in
    `cancelled`.
    """

    margin: timedelta = timedelta(seconds=10)
    skip_to: dict[str, timedelta] = field(default_factory=dict)
    block: set[str] = field(default_factory=set)
    deadline: datetime | None = None
    cancelled: list[str] = field(default_factory=list)

    @activity.defn(name=PREPARE_WORKSPACE)
    async def prepare_workspace(self, spec: WorkspaceSpec) -> WorkspaceHandle:
        handle = await super().prepare_workspace(spec)
        if self.deadline is None:
            self.deadline = await (await time_skipping_env()).get_current_time() + DEADLINE_IN
        return handle.model_copy(update={"job_started_at": self.deadline + self.margin - GITHUB_JOB_LIMIT})

    async def _step(self, step: str) -> None:
        if step in self.skip_to and self.deadline is not None:
            env = await time_skipping_env()
            activity.heartbeat()
            await env.sleep(self.deadline + self.skip_to[step] - await env.get_current_time())
        if step not in self.block:
            return
        try:
            while True:  # until the run cancels it, which a heartbeat delivers
                activity.heartbeat()
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            self.cancelled.append(step)
            raise

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        await self._step(spec.prompt_name)
        return await super().agent_step(spec)

    @activity.defn(name=CHECKPOINT)
    async def checkpoint(self, spec: CheckpointInput) -> CheckpointResult:
        await self._step(CHECKPOINT)
        return await super().checkpoint(spec)


async def _result(fakes: JobClock, workflow_id: str) -> RunResult:
    run = github_run(job_deadline_margin=fakes.margin)
    async with started(fakes, workflow_id, run, real=[fakes.agent_step, fakes.checkpoint]) as handle:
        async with asyncio.timeout(30):  # a step the limit did not cancel would hold the run
            return await handle.result()


def _ended_at_job_limit(fakes: JobClock, result: RunResult) -> None:
    assert (result.outcome, result.summary) == (RunOutcome.NEEDS_HUMAN, JOB_LIMIT_REACHED)
    assert finished(fakes) == RunOutcome.NEEDS_HUMAN
    assert any(JOB_LIMIT_REACHED in n.body for n in fakes.of(NOTIFY))
    assert fakes.of(CANCEL_GITHUB_RUNNER)


async def test_a_step_that_would_start_past_the_jobs_deadline_is_not_started() -> None:
    # Implement, started in time, moves the clock past the deadline, short of the limit (the default margin).
    fakes = JobClock(margin=timedelta(minutes=30), skip_to={"implement": timedelta(seconds=1)})
    result = await _result(fakes, "run-github-deadline")

    _ended_at_job_limit(fakes, result)
    called = names(fakes)
    assert called.index(CHECKPOINT) > called.index(AGENT_STEP)  # implement, started in time, finished and pushed
    assert [s.stage_id for s in fakes.of(SHELL_STEP)] == ["setup"]  # the checks after it never started
    assert [s.prompt_name for s in fakes.of(AGENT_STEP)] == ["implement"]


@pytest.mark.parametrize("step", ["implement", CHECKPOINT])
async def test_a_step_running_at_the_jobs_limit_is_cancelled_and_the_branch_keeps_what_was_pushed(step: str) -> None:
    # Started in time, `step` moves the clock past the job's limit and runs on.
    fakes = JobClock(skip_to={step: timedelta(seconds=11)}, block={step})
    result = await _result(fakes, f"run-github-limit-{step}")

    _ended_at_job_limit(fakes, result)
    assert fakes.cancelled == [step]
    called = names(fakes)
    assert CHECKPOINT not in called  # none pushed past the limit (`fakes.checkpoint` records one only once it returns)
    assert TEARDOWN_WORKSPACE not in called
