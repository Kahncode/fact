"""
Ending a run from inside a step: `RunEnded` carries the run's end to the framework's lifecycle.

A required step that does not pass raises it, so a project never checks every step's outcome to stop: the lifecycle
(`fact.sdk.lifecycle`) catches it and ends the run as it says. Project code never raises or catches it.
"""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import RunEndCause, RunOutcome, StepOutcome
    from fact.core.run_end import RunEnd
    from fact.core.types import RunResult, StepResult

if TYPE_CHECKING:
    from fact.sdk.run import Run


class RunEnded(Exception):  # noqa: N818 - not an error: the run's end, raised to unwind the steps
    """The run ends with `result`: raised by a step, caught by the lifecycle."""

    def __init__(self, result: RunResult) -> None:
        super().__init__(result.summary)
        self.result = result


def step_ended(stage_id: str, step: StepResult) -> RunResult:
    """Return the run's end after a step that did not pass: `needs_human` if it needs a person, else `failed`."""
    outcome = RunOutcome.NEEDS_HUMAN if step.outcome == StepOutcome.NEEDS_HUMAN else RunOutcome.FAILED
    return RunResult(outcome=outcome, summary=f"{stage_id} ended {step.outcome}: {step.summary}")


def needs_human(summary: str, *, end: RunEnd | None = None) -> RunEnded:
    """
    Return the end of a run that needs a person, such as a loop out of attempts a person did not send round again.

    `summary` is the prose the task's comment says; `end`, when given, says as data which stage ended it and how, for
    the held card. A project may pass one or leave it out.
    """
    return RunEnded(RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary=summary, end=end))


def stage_end(run: Run, stage_id: str, cause: RunEndCause, limit: int | None = None) -> RunEnd:
    """Return the `RunEnd` of `stage_id` ending the run with `cause`: at the attempt number of its last step."""
    return RunEnd(stage=stage_id, attempt=run.attempts(stage_id), limit=limit, cause=cause)
