"""A run's instructions (Done, Reschedule, Run now) reach every new agent session of the run, never a resumed one."""

from datetime import UTC, datetime

from fact.core.activity_contract import AGENT_STEP
from fact.core.conversation import InstructionDelivery, InstructionSource, RunInstruction, StepInstruction
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.types import StepResult
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import run_input

ROTATED = RunInstruction(author="Ada", at=datetime(2026, 12, 3, 9, 30, tzinfo=UTC), text="I rotated the key.")
RETRYABLE = StepResult(
    outcome=StepOutcome.NEEDS_HUMAN,
    summary="rate limited",
    outputs={"status": "blocked", "retryable": True, "blocker": "API rate limit"},
    session_id="s-1",
)
SECTION = "## Instructions from Ada (03 Dec 2026 09:30 UTC)\n\nI rotated the key."
RECEIVED = StepInstruction(
    author="Ada",
    at=ROTATED.at,
    source=InstructionSource.NEXT_RUN,
    delivery=InstructionDelivery.CONTEXT,
    text="I rotated the key.",
)


async def test_every_new_session_of_the_run_gets_its_instructions() -> None:
    fakes = FakeActivities(implement_script=[RETRYABLE])
    run = run_input().model_copy(update={"instructions": [ROTATED]})

    result, _ = await run_standard(fakes, "run-instructions", run)

    assert result.outcome == RunOutcome.SUCCEEDED
    sessions = fakes.of(AGENT_STEP)
    assert [(s.stage_id, s.resume_session_id is not None) for s in sessions] == [
        ("implement", False),
        ("implement", True),  # resumed: its history already holds them
        ("review", False),
        ("learn", False),
        ("describe_change", False),
        ("classify", False),
    ]
    assert [SECTION in s.context for s in sessions] == [True, False, True, True, True, True]
    assert [s.instructions for s in sessions] == [[RECEIVED], [], *[[RECEIVED]] * 4]  # its row's
    assert "## Additional instructions" not in sessions[0].context  # Add instruction's section stays its own


async def test_a_run_without_instructions_has_no_such_section() -> None:
    fakes = FakeActivities()

    await run_standard(fakes, "run-no-instructions")

    assert not any("## Instructions from" in s.context for s in fakes.of(AGENT_STEP))
    assert not any(s.instructions for s in fakes.of(AGENT_STEP))  # its row records none
