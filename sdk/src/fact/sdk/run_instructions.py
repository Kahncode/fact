"""
Instructions for the run (`05-domain-model.md`, Instructions): what people said on Done, Reschedule or Run now.

They are in `RunInput.instructions` and go into the context of every agent session the run starts, one section per
instruction, apart from Add instruction's `## Additional instructions`, which reaches the next session only
(`fact.sdk.steering`). A resumed session already has them in its history, so it does not get them again.
"""

from collections.abc import Sequence

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.conversation import InstructionDelivery, InstructionSource, RunInstruction, StepInstruction


def heading(instruction: RunInstruction) -> str:
    """Name who said it and when, in UTC."""
    return f"## Instructions from {instruction.author} ({instruction.at:%d %b %Y %H:%M} UTC)"


def with_run_instructions(context: str, instructions: Sequence[RunInstruction]) -> str:
    """Append the run's instructions to a new session's context, oldest first."""
    if not instructions:
        return context
    sections = "\n\n".join(f"{heading(each)}\n\n{each.text}" for each in instructions)
    return f"{context}\n\n{sections}".lstrip()


def received(instructions: Sequence[RunInstruction]) -> list[StepInstruction]:
    """Return the run's instructions as a new session's step records them (`steps.instructions`), oldest first."""
    return [
        StepInstruction(
            author=each.author,
            at=each.at,
            source=InstructionSource.NEXT_RUN,
            delivery=InstructionDelivery.CONTEXT,
            text=each.text,
        )
        for each in instructions
    ]
