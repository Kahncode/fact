"""`fact.sdk.asking`: what a blocked answer needs from a person, and the resume context once they answered."""

import pytest
from fact.core.enums import HumanNeed, StepOutcome
from fact.core.gates import GateAnswer, GateDecision
from fact.core.types import StepResult
from fact.sdk.asking import Answered, Need, need_of, resume_context

BLOCKED = "I am blocked and cannot go on: no key\n\nHow should I proceed?"
ACTION, INSTRUCTION = HumanNeed.ACTION, HumanNeed.INSTRUCTION


@pytest.mark.parametrize(
    ("outcome", "outputs", "need"),
    [
        (StepOutcome.NEEDS_HUMAN, {"question": "  v1 or v2?  "}, Need(human_need=INSTRUCTION, text="v1 or v2?")),
        (
            StepOutcome.NEEDS_HUMAN,
            {"human_need": "instruction", "question": "v1?"},
            Need(human_need=INSTRUCTION, text="v1?"),
        ),
        (StepOutcome.NEEDS_HUMAN, {"question": "   "}, None),
        (StepOutcome.NEEDS_HUMAN, {"blocker": "no key"}, Need(human_need=INSTRUCTION, text=BLOCKED)),
        (StepOutcome.NEEDS_HUMAN, {"question": "", "blocker": " no key "}, Need(human_need=INSTRUCTION, text=BLOCKED)),
        (StepOutcome.NEEDS_HUMAN, {"question": "v1?", "blocker": "no key"}, Need(human_need=INSTRUCTION, text="v1?")),
        (
            StepOutcome.NEEDS_HUMAN,
            {"human_need": "action", "action": " Add the secret ", "blocker": "no key"},
            Need(human_need=ACTION, text="Add the secret"),
        ),
        # an action without its steps is asked as an instruction, from what it has
        (
            StepOutcome.NEEDS_HUMAN,
            {"human_need": "action", "blocker": "no key"},
            Need(human_need=INSTRUCTION, text=BLOCKED),
        ),
        (StepOutcome.NEEDS_HUMAN, {"blocker": "  "}, None),
        (StepOutcome.NEEDS_HUMAN, {}, None),
        (StepOutcome.PASSED, {"question": "v1 or v2?"}, None),  # done: nothing to ask
    ],
)
def test_need_of(outcome: StepOutcome, outputs: dict, need: Need | None) -> None:
    assert need_of(StepResult(outcome=outcome, outputs=outputs)) == need


def _answered(note: str) -> Answered:
    return Answered(answer=GateAnswer(gate_id="needs_human-1", decision=GateDecision.APPROVE, note=note))


def test_an_action_resumes_saying_the_person_did_it_with_their_instructions() -> None:
    context = resume_context(Need(human_need=ACTION, text="Add the secret"), _answered("It is named KEY"))

    assert "## A person did what you asked" in context
    assert "> Add the secret" in context
    assert "It is named KEY" in context


def test_an_instruction_resumes_with_the_answer() -> None:
    context = resume_context(Need(human_need=INSTRUCTION, text="v1 or v2?"), _answered("v2"))

    assert context.startswith("## A person answered your question")
    assert "> v1 or v2?" in context
    assert "### Instructions\n\nv2" in context
