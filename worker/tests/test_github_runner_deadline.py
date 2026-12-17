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
    FILE_FOLLOW_UPS,
    NOTIFY,
    PREPARE_WORKSPACE,
    SHELL_STEP,
    TEARDOWN_WORKSPACE,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.follow_ups import FileFollowUpsInput, FileFollowUpsResult, OpenTask, OpenTasks
from fact.core.git_inputs import CheckpointInput, CheckpointResult
from fact.core.pools import GITHUB_JOB_LIMIT
from fact.core.step_inputs import AgentStepInput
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
        try:
            await self._skip(step)
            while step in self.block:  # until the run cancels it, which a heartbeat delivers
                activity.heartbeat()
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:  # maybe while the clock still moves: it is past the limit by then
            self.cancelled.append(step)
            raise

    async def _skip(self, step: str) -> None:
        if step in self.skip_to and self.deadline is not None:
            env = await time_skipping_env()
            activity.heartbeat()
            await env.sleep(self.deadline + self.skip_to[step] - await env.get_current_time())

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


@dataclass
class LeavesFollowUpsNearTheLimit(JobClock):
    """Implement leaves follow-ups, an open idea exists, and `file_follow_ups` records what it is asked to file."""

    filed: list[FileFollowUpsInput] = field(default_factory=list)

    @activity.defn(name=FILE_FOLLOW_UPS)
    async def file_follow_ups(self, spec: FileFollowUpsInput) -> FileFollowUpsResult:
        self.filed.append(spec)
        return FileFollowUpsResult(created={"follow-ups": "gh:acme/widget#9"} if spec.proposal is not None else {})


@pytest.mark.parametrize(
    ("skip_to", "block"),
    [
        ({"implement": timedelta(seconds=1)}, set()),  # past the deadline: the dedupe session is not started
        ({"dedupe_follow_ups": timedelta(seconds=11)}, {"dedupe_follow_ups"}),  # cancelled at the job's limit
    ],
    ids=["past-deadline", "at-limit"],
)
async def test_the_jobs_limit_files_every_follow_up_as_new_and_the_run_still_ends(
    skip_to: dict[str, timedelta], block: set[str]
) -> None:
    answer = {"status": "done", "summary": "done", "follow_ups": [{"title": "Idea 1", "body": "Maybe."}]}
    fakes = LeavesFollowUpsNearTheLimit(
        margin=timedelta(minutes=30) if "implement" in skip_to else timedelta(seconds=10),
        skip_to=skip_to,
        block=block,
        implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)],
        open_tasks=OpenTasks(tasks=[OpenTask(key="gh:acme/widget#5", title="Idea 1", state="idea")]),
    )
    run = github_run(job_deadline_margin=fakes.margin)
    real = [fakes.agent_step, fakes.checkpoint, fakes.file_follow_ups]
    async with started(fakes, f"run-github-follow-ups-{'-'.join(skip_to)}", run, real=real) as handle:
        async with asyncio.timeout(30):
            result = await handle.result()

    [spec] = fakes.filed
    assert spec.proposal is not None
    assert spec.appends == []
    assert spec.dedupe_warning is not None
    assert JOB_LIMIT_REACHED in spec.dedupe_warning
    assert fakes.cancelled == sorted(block)
    assert finished(fakes) == result.outcome
