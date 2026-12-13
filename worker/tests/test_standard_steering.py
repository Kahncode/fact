"""
Add instruction on a running `Standard` run: the agent session running when it comes takes it, else the next one.

Each instruction reaches one session once, is recorded once in the task's conversation, and the `status` query says
where it is; a worker restart between the signal and the delivery neither loses nor repeats it.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
from fact.core.activity_contract import (
    AGENT_INTERRUPTED,
    AGENT_STEP,
    DELIVER_STEERING,
    RECORD_MESSAGE,
    RECORD_STEP_INSTRUCTIONS,
    STEERING_DELIVERED,
)
from fact.core.conversation import (
    InstructionDelivery,
    InstructionSource,
    RecordMessageInput,
    RunInstruction,
    StepInstruction,
)
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.gates import (
    INSTRUCT,
    STATUS,
    GateDecision,
    SteeringDelivery,
    SteeringInstruction,
    SteeringState,
    WorkflowStatus,
)
from fact.core.step_inputs import AgentStepInput, DeliverSteeringInput, SteeringDeliveredInput
from fact.core.types import RunResult, StepResult
from fact.sdk.sessions import INTERRUPTED
from fact.sdk.steering import STEERING_HEADING
from gate_harness import answer, open_gate, until_seen
from standard_env import WORKFLOW_QUEUE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, workers
from standard_inputs import run_input
from standard_question_fakes import blocked
from temporal_env import terminate_if_running, time_skipping_env
from temporalio import activity
from temporalio.client import WorkflowHandle
from temporalio.exceptions import ApplicationError

TEXT = "use the widget fixture"
AT = datetime(2026, 12, 10, 12, tzinfo=UTC)
INSTRUCTION = SteeringInstruction(text=TEXT, author="octo", at=AT)


@dataclass
class SteeringFakes(FakeActivities):
    """
    The first implement session runs until an instruction was handed to it, then ends (or its worker stops).

    `takes`: whether the running session takes what it is handed (`deliver_steering` sees it); `found`: what the
    attempt's events file says it took (`steering_delivered`), beside what it was seen taking.
    """

    takes: bool | None = True  # None: it is still waiting for the session when the step ends, and is canceled
    interrupted: bool = False  # the worker stops during the first implement session, after the instruction came
    found: list[str] = field(default_factory=list)
    running: asyncio.Event = field(default_factory=asyncio.Event)  # the first implement session started
    handed: asyncio.Event = field(default_factory=asyncio.Event)
    taken: list[str] = field(default_factory=list)
    settled: asyncio.Event = field(default_factory=asyncio.Event)  # the step ended: `steering_delivered` was asked

    @activity.defn(name=AGENT_STEP)
    async def agent_step(self, spec: AgentStepInput) -> StepResult:
        if spec.prompt_name != "implement" or spec.attempt != 1 or self.implement_script:
            return await super().agent_step(spec)
        self._call(AGENT_STEP, spec)
        self.running.set()
        await self.handed.wait()  # the person's instruction came while this session ran
        # It ends once the workflow saw the delivery's result. Ended the moment the delivery completes, the step's end
        # can reach the workflow first: it cancels the delivery it has not seen complete, and the legacy test server
        # rejects a cancel of an activity it just completed (ACTIVITY_UNKNOWN), so the run hangs. The workflow is
        # right either way: what a canceled delivery handed is settled from the events file (`steering_delivered`).
        if self.takes is not None and self.client is not None:
            await until_seen(self.client.get_workflow_handle(activity.info().workflow_id), DELIVER_STEERING)
        if self.interrupted:
            msg = "the worker stopped during the implement session"
            raise ApplicationError(msg, "s-1", type=AGENT_INTERRUPTED, non_retryable=True)
        outputs = {"title": "feat(widget): add the widget", "step_id": "st-implement"}
        return StepResult(outcome=StepOutcome.PASSED, summary="done", outputs=outputs, session_id="s-1")

    @activity.defn(name=DELIVER_STEERING)
    async def deliver_steering(self, spec: DeliverSteeringInput) -> bool:
        self._call(DELIVER_STEERING, spec)
        if self.takes:
            self.taken.append(spec.steering_id)
        self.handed.set()
        if self.takes is None:  # until the step ended: the workflow canceled it before `steering_delivered`
            await self.settled.wait()
            return False
        return self.takes

    @activity.defn(name=STEERING_DELIVERED)
    async def steering_delivered(self, spec: SteeringDeliveredInput) -> list[str]:
        self._call(STEERING_DELIVERED, spec)
        self.settled.set()
        return [*self.taken, *self.found]

    @activity.defn(name=RECORD_MESSAGE)
    async def record_message(self, spec: RecordMessageInput) -> None:
        self._call(RECORD_MESSAGE, spec)


@asynccontextmanager
async def started(
    fakes: SteeringFakes, workflow_id: str, *, cached: bool = True, instructions: list[RunInstruction] | None = None
) -> AsyncIterator[WorkflowHandle]:
    env = await time_skipping_env()
    real = [fakes.deliver_steering, fakes.steering_delivered, fakes.record_message]
    async with workers(env.client, fakes, STANDARD, real, cached=cached):
        fakes.client = env.client
        handle = await env.client.start_workflow(
            STANDARD.run,
            run_input().model_copy(update={"instructions": instructions or []}),
            id=workflow_id,
            task_queue=WORKFLOW_QUEUE,
            result_type=RunResult,
        )
        try:
            yield handle
        finally:
            await terminate_if_running(handle)


async def _implement_running(fakes: SteeringFakes) -> None:
    await asyncio.wait_for(fakes.running.wait(), timeout=30)


def _with_text(fakes: FakeActivities) -> list[AgentStepInput]:
    return [s for s in fakes.of(AGENT_STEP) if TEXT in s.context]


def _recorded(fakes: FakeActivities) -> list[tuple[str, str, str, str | None, str]]:
    return [(m.key, m.author, m.source, m.stage_id, m.body) for m in fakes.of(RECORD_MESSAGE)]


async def test_an_instruction_reaches_the_running_session_and_no_later_one() -> None:
    fakes = SteeringFakes()
    async with started(fakes, "run-steer-running") as handle:
        await _implement_running(fakes)
        await handle.signal(INSTRUCT, INSTRUCTION)
        result: RunResult = await handle.result()
        status = await handle.query(STATUS, result_type=WorkflowStatus)

    assert result.outcome == RunOutcome.SUCCEEDED
    implement = fakes.of(AGENT_STEP)[0]
    assert (implement.prompt_name, implement.steering) == ("implement", True)
    (handed,) = fakes.of(DELIVER_STEERING)
    assert (handed.stage_id, handed.attempt, handed.steering_id) == ("implement", implement.attempt, "i1")
    assert handed.handle == implement.handle
    assert handed.text == f"{STEERING_HEADING}\n\n{TEXT}"  # the session's next user message
    assert _with_text(fakes) == []  # no later session's context
    assert _recorded(fakes) == [("steering-i1", "octo", "steering", "implement", TEXT)]
    (shown,) = status.steering
    assert (shown.state, shown.delivery, shown.stage_id, shown.attempt, shown.author, shown.at) == (
        SteeringState.DELIVERED,
        SteeringDelivery.RUNNING_SESSION,
        "implement",
        implement.attempt,
        "octo",
        AT,
    )
    assert status.instructions == []  # no longer queued


async def test_the_step_records_the_instructions_its_session_received_on_its_row() -> None:
    rotated = RunInstruction(author="Ada", at=datetime(2026, 12, 3, 9, 30, tzinfo=UTC), text="I rotated the key.")
    fakes = SteeringFakes()
    async with started(fakes, "run-steer-recorded", instructions=[rotated]) as handle:
        await _implement_running(fakes)
        await handle.signal(INSTRUCT, INSTRUCTION)
        result: RunResult = await handle.result()

    assert result.outcome == RunOutcome.SUCCEEDED
    next_run = StepInstruction(
        author="Ada",
        at=rotated.at,
        source=InstructionSource.NEXT_RUN,
        delivery=InstructionDelivery.CONTEXT,
        text=rotated.text,
    )
    steered = StepInstruction(
        author="octo",
        at=AT,
        source=InstructionSource.ADD_INSTRUCTION,
        delivery=InstructionDelivery.RUNNING_SESSION,
        text=TEXT,
    )
    implement = fakes.of(AGENT_STEP)[0]
    assert implement.instructions == [next_run]  # recorded by the step at its start
    (recorded,) = fakes.of(RECORD_STEP_INSTRUCTIONS)  # and the one it took while it ran, once it ended
    assert (recorded.step_id, recorded.instructions) == ("st-implement", [next_run, steered])


async def test_an_instruction_in_the_next_sessions_context_is_on_its_step_from_the_start() -> None:
    fakes = SteeringFakes(implement_script=[blocked("Use the v1 or the v2 widget API?")], gate_decisions=None)
    async with started(fakes, "run-steer-next-recorded") as handle:
        gate = await open_gate(handle)
        await handle.signal(INSTRUCT, INSTRUCTION)
        await answer(handle, gate.gate_id, GateDecision.APPROVE, "v2")
        await handle.result()

    (resumed,) = _with_text(fakes)
    assert resumed.instructions == [
        StepInstruction(
            author="octo",
            at=AT,
            source=InstructionSource.ADD_INSTRUCTION,
            delivery=InstructionDelivery.CONTEXT,
            text=TEXT,
        )
    ]
    assert [s.instructions for s in fakes.of(AGENT_STEP) if s is not resumed] == [[]] * (len(fakes.of(AGENT_STEP)) - 1)
    assert fakes.of(RECORD_STEP_INSTRUCTIONS) == []  # nothing came while a session ran


async def test_an_instruction_with_no_session_running_goes_with_the_next_session_once() -> None:
    fakes = SteeringFakes(implement_script=[blocked("Use the v1 or the v2 widget API?")], gate_decisions=None)
    async with started(fakes, "run-steer-next") as handle:
        gate = await open_gate(handle)  # no session runs while the gate waits
        await handle.signal(INSTRUCT, INSTRUCTION)
        queued = await handle.query(STATUS, result_type=WorkflowStatus)
        await answer(handle, gate.gate_id, GateDecision.APPROVE, "v2")
        result: RunResult = await handle.result()
        status = await handle.query(STATUS, result_type=WorkflowStatus)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert queued.instructions == [TEXT]
    assert queued.steering[0].state == SteeringState.QUEUED
    (resumed,) = _with_text(fakes)  # once, in the next session's context
    assert (resumed.prompt_name, resumed.resume_session_id) == ("implement", "s-1")
    assert resumed.context.endswith(f"{STEERING_HEADING}\n\n{TEXT}")
    assert fakes.of(DELIVER_STEERING) == []
    assert _recorded(fakes) == [("steering-i1", "octo", "steering", "implement", TEXT)]
    assert (status.steering[0].state, status.steering[0].delivery) == (
        SteeringState.DELIVERED,
        SteeringDelivery.NEXT_SESSION,
    )


@pytest.mark.parametrize(
    ("found", "delivery"),
    [([], SteeringDelivery.NEXT_SESSION), (["i1"], SteeringDelivery.RUNNING_SESSION)],
    ids=["not-taken-before-the-restart", "taken-before-the-restart"],
)
async def test_a_worker_restart_between_the_signal_and_the_delivery_neither_loses_nor_repeats_it(
    found: list[str], delivery: SteeringDelivery
) -> None:
    # handed, never seen taken; the worker stops; the attempt's events file says whether the session had it
    fakes = SteeringFakes(takes=False, interrupted=True, found=found)
    async with started(fakes, f"run-steer-restart-{delivery}", cached=False) as handle:  # every task replays
        await _implement_running(fakes)
        await handle.signal(INSTRUCT, INSTRUCTION)
        result: RunResult = await handle.result()
        status = await handle.query(STATUS, result_type=WorkflowStatus)

    assert result.outcome == RunOutcome.SUCCEEDED
    first, resumed = (s for s in fakes.of(AGENT_STEP) if s.prompt_name == "implement")
    assert (resumed.attempt, resumed.resume_session_id) == (first.attempt + 1, "s-1")
    (asked,) = fakes.of(STEERING_DELIVERED)
    assert (asked.stage_id, asked.attempt) == ("implement", first.attempt)
    if delivery == SteeringDelivery.NEXT_SESSION:  # not lost: the resumed session has it, once
        assert _with_text(fakes) == [resumed]
        assert resumed.context == f"{INTERRUPTED}\n\n{STEERING_HEADING}\n\n{TEXT}"
    else:  # not repeated: the interrupted session already had it
        assert _with_text(fakes) == []
    assert _recorded(fakes) == [("steering-i1", "octo", "steering", "implement", TEXT)]
    assert (status.steering[0].state, status.steering[0].delivery) == (SteeringState.DELIVERED, delivery)


async def test_an_instruction_the_session_ended_without_goes_with_the_next_session() -> None:
    fakes = SteeringFakes(takes=None)  # handed, still waiting when the implement session ends
    async with started(fakes, "run-steer-ended") as handle:
        await _implement_running(fakes)
        await handle.signal(INSTRUCT, INSTRUCTION)
        result: RunResult = await handle.result()
        status = await handle.query(STATUS, result_type=WorkflowStatus)

    assert result.outcome == RunOutcome.SUCCEEDED
    assert len(fakes.of(DELIVER_STEERING)) == 1
    (asked,) = fakes.of(STEERING_DELIVERED)
    assert asked.stage_id == "implement"
    (later,) = _with_text(fakes)  # the next session, once
    assert later.prompt_name != "implement"
    assert later.context.endswith(f"{STEERING_HEADING}\n\n{TEXT}")
    assert _recorded(fakes) == [("steering-i1", "octo", "steering", later.stage_id, TEXT)]
    assert (status.steering[0].delivery, status.steering[0].stage_id) == (
        SteeringDelivery.NEXT_SESSION,
        later.stage_id,
    )
