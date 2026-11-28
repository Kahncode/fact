"""
Ending a run from inside a step: `RunEnded` carries the run's end to the framework's lifecycle.

A required step that does not pass raises it, so a project never checks every step's outcome to stop: the lifecycle
(`fact.sdk.lifecycle`) catches it and ends the run as it says. Project code never raises or catches it.
"""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import RunOutcome, StepOutcome
    from fact.core.types import RunResult, StepResult


class RunEnded(Exception):  # noqa: N818 - not an error: the run's end, raised to unwind the steps
    """The run ends with `result`: raised by a step, caught by the lifecycle."""

    def __init__(self, result: RunResult) -> None:
        super().__init__(result.summary)
        self.result = result


def step_ended(stage_id: str, step: StepResult) -> RunResult:
    """Return the run's end after a step that did not pass: `needs_human` if it needs a person, else `failed`."""
    outcome = RunOutcome.NEEDS_HUMAN if step.outcome == StepOutcome.NEEDS_HUMAN else RunOutcome.FAILED
    return RunResult(outcome=outcome, summary=f"{stage_id} ended {step.outcome}: {step.summary}")


def needs_human(summary: str) -> RunEnded:
    """Return the end of a run that needs a person, such as a loop out of attempts a person did not send round again."""
    return RunEnded(RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary=summary))
