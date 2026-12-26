"""
Add instruction with no session to take it: the next agent session gets it in its context, once.

The instruction comes while a gate waits, or the running session ends or its worker stops before it took it; a worker
restart between the signal and the delivery neither loses nor repeats it.
"""

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    DELIVER_STEERING,
    RECORD_STEP_INSTRUCTIONS,
    STEERING_DELIVERED,
)
from fact.core.conversation import (
    InstructionDelivery,
    InstructionSource,
    StepInstruction,
)
from fact.core.enums import RunOutcome
from fact.core.gates import (
    INSTRUCT,
    STATUS,
    GateDecision,
    SteeringDelivery,
    SteeringState,
    WorkflowStatus,
)
from fact.core.types import RunResult
from fact.sdk.sessions import INTERRUPTED
from fact.sdk.steering import STEERING_HEADING
from gate_harness import answer, open_gate
from standard_question_fakes import blocked
from standard_variants import OnlyImplements
from steering_fakes import AT, INSTRUCTION, TEXT, SteeringFakes, _implement_running, _recorded, _with_text, started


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
    run_id = f"run-steer-restart-{delivery}"
    async with started(fakes, run_id, OnlyImplements, cached=False) as handle:  # every task replays
        await _implement_running(fakes)
        await handle.signal(INSTRUCT, INSTRUCTION)
        result: RunResult = await handle.result()
        status = await handle.query(STATUS, result_type=WorkflowStatus)

    assert result.outcome == RunOutcome.NOTHING_TO_DO  # it went on to its end: `OnlyImplements` opens no PR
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
