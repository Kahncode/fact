"""
Add instruction on a running `Standard` run: the agent session running when it comes takes it, else the next one.

Each instruction reaches one session once, is recorded once in the task's conversation, and the `status` query says
where it is; a worker restart between the signal and the delivery neither loses nor repeats it.
"""

from datetime import UTC, datetime

from fact.core.activity_contract import (
    AGENT_STEP,
    DELIVER_STEERING,
    RECORD_STEP_INSTRUCTIONS,
)
from fact.core.conversation import (
    InstructionDelivery,
    InstructionSource,
    RunInstruction,
    StepInstruction,
)
from fact.core.enums import RunOutcome
from fact.core.gates import (
    INSTRUCT,
    STATUS,
    SteeringDelivery,
    SteeringState,
    WorkflowStatus,
)
from fact.core.types import RunResult
from fact.sdk.steering import STEERING_HEADING
from steering_fakes import AT, INSTRUCTION, TEXT, SteeringFakes, _implement_running, _recorded, _with_text, started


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
