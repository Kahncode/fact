"""The framework's `follow_ups` step: what a run's agents left for later, filed once at its end, never ready."""

import asyncio

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    FILE_FOLLOW_UPS,
    REPORT_STATUS,
    AgentStepInput,
    FileFollowUpsInput,
    FileFollowUpsResult,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.types import RunResult, StepResult
from gate_harness import POLL_S, WAIT_S
from lifecycle_workflows import LeavesFollowUps, LeavesFollowUpsThenFails, LeavesFollowUpsThenStops
from standard_env import WORKFLOW_QUEUE
from standard_harness import FakeActivities, finished, workers
from standard_inputs import RUN_URL, run_input
from temporal_env import time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError

FOLLOW_UPS = [
    {"title": "refactor(sdk): the proper fix", "body": "Replace `x()`.", "status": "planned", "labels": ["type:chore"]},
    {"title": "Ship it now", "body": "Start at once.", "status": "ready"},  # refused, never downgraded
    *({"title": f"Idea {i}", "body": "Maybe."} for i in range(1, 6)),  # status left out: an idea
    {"title": "refactor(sdk):  the PROPER fix", "body": "Again."},  # the same title: kept once
]


class Filer:
    """`file_follow_ups`: records each call, creates a key per task, or fails with `fail`."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[FileFollowUpsInput] = []
        self.fail = fail

    @activity.defn(name=FILE_FOLLOW_UPS)
    async def file_follow_ups(self, spec: FileFollowUpsInput) -> FileFollowUpsResult:
        self.calls.append(spec)
        if self.fail is not None:
            raise self.fail
        return FileFollowUpsResult(created={t.ref: f"gh:acme/widget#{i}" for i, t in enumerate(spec.proposal.create)})


class SecondSessionWorks(FakeActivities):
    """The first implement session leaves follow-ups; the next one runs until it is canceled."""

    def __init__(self, answer: dict[str, object]) -> None:
        super().__init__(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)])
        self.working = asyncio.Event()

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if self.implement_script:
            return await super().agent_step(spec)
        self._call(AGENT_STEP, spec)
        self.working.set()
        while True:
            activity.heartbeat()
            await asyncio.sleep(POLL_S)


async def _run(filer: Filer) -> tuple[RunResult, FakeActivities]:
    answer = {"status": "done", "summary": "done", "follow_ups": FOLLOW_UPS}
    fakes = FakeActivities(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)])
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUps, real=[filer.file_follow_ups]):
        result = await env.client.execute_workflow(
            LeavesFollowUps.run, run_input(), id="run-follow-ups", task_queue=WORKFLOW_QUEUE, result_type=RunResult
        )
    return result, fakes


async def test_a_run_that_only_left_follow_ups_files_five_never_ready_and_succeeds() -> None:
    filer = Filer()

    result, fakes = await _run(filer)

    assert result.outcome == RunOutcome.SUCCEEDED  # its follow-ups are its `tasks` output
    *_, ended = fakes.of(REPORT_STATUS)  # its work is done: the task closes, naming what it filed
    assert (ended.event, ended.detail) == ("completed", ", ".join(f"gh:acme/widget#{i}" for i in range(5)))
    [tasks] = result.outputs
    assert tasks.data["created"] == {f"follow-up-{i}": f"gh:acme/widget#{i - 1}" for i in range(1, 6)}
    [spec] = filer.calls  # once per run
    created = spec.proposal.create
    assert [(t.title, t.ready, t.idea) for t in created] == [
        ("refactor(sdk): the proper fix", False, False),  # planned
        *((f"Idea {i}", False, True) for i in range(1, 5)),
    ]
    assert created[0].labels == ["type:chore"]
    assert created[0].body.startswith("Replace `x()`.")
    assert RUN_URL in created[0].body
    assert spec.not_created == ["Idea 5"]
    [rejected] = spec.rejected
    assert rejected.startswith("Ship it now")


async def test_a_failure_to_file_leaves_the_outcome_as_it_was() -> None:
    result, fakes = await _run(Filer(fail=ApplicationError("GitHub is down", non_retryable=True)))

    assert (result.outcome, result.outputs) == (RunOutcome.NOTHING_TO_DO, [])
    assert fakes.of(REPORT_STATUS)[-1].event == "nothing_to_do"  # still held


@pytest.mark.parametrize(
    "failure",
    [
        StepResult(outcome=StepOutcome.FAILED_ERROR, summary="broke"),  # a step ends the run `failed`
        ApplicationError("the session crashed", non_retryable=True),  # a Temporal failure escapes `steps()`
    ],
    ids=["failed_step", "temporal_failure"],
)
async def test_a_failed_run_still_files_its_follow_ups(failure: StepResult | Exception) -> None:
    answer = {"status": "done", "summary": "designed", "follow_ups": FOLLOW_UPS[:1]}
    fails = [failure, failure]  # a `failed_error` session is tried once more
    fakes = FakeActivities(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer), *fails])
    filer = Filer()
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUpsThenFails, real=[filer.file_follow_ups]):
        handle = await env.client.start_workflow(
            LeavesFollowUpsThenFails.run,
            run_input(),
            id=f"run-fails-{type(failure).__name__}",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )
        if isinstance(failure, Exception):
            with pytest.raises(WorkflowFailureError):
                await handle.result()
        else:
            assert (await handle.result()).outcome == RunOutcome.FAILED

    [spec] = filer.calls
    assert [t.title for t in spec.proposal.create] == ["refactor(sdk): the proper fix"]
    assert finished(fakes) == RunOutcome.FAILED


async def test_a_person_stopping_the_run_files_none_of_its_follow_ups() -> None:
    fakes = SecondSessionWorks({"status": "done", "summary": "designed", "follow_ups": FOLLOW_UPS[:1]})
    filer = Filer()
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUpsThenFails, real=[filer.file_follow_ups]):
        handle = await env.client.start_workflow(
            LeavesFollowUpsThenFails.run,
            run_input(),
            id="run-stopped",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )
        async with asyncio.timeout(WAIT_S):
            await fakes.working.wait()  # the second session runs: the first left its follow-ups
        await handle.cancel(reason="not now")
        result = await handle.result()

    assert result.outcome == RunOutcome.STOPPED
    assert filer.calls == []
    assert finished(fakes) == RunOutcome.STOPPED


async def test_a_run_whose_steps_end_it_stopped_files_none_of_its_follow_ups() -> None:
    answer = {"status": "done", "summary": "designed", "follow_ups": FOLLOW_UPS[:1]}
    fakes = FakeActivities(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=answer)])
    filer = Filer()
    env = await time_skipping_env()
    async with workers(env.client, fakes, LeavesFollowUpsThenStops, real=[filer.file_follow_ups]):
        result = await env.client.execute_workflow(
            LeavesFollowUpsThenStops.run,
            run_input(),
            id="run-ends-stopped",
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )

    assert result.outcome == RunOutcome.STOPPED
    assert filer.calls == []
    assert finished(fakes) == RunOutcome.STOPPED
