"""What an `Agent` step's sessions give back (`fact.sdk.steps`): its result, or the step of a session that failed."""

from dataclasses import dataclass

from pydantic import BaseModel
from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import StepOutcome
    from fact.core.payload_text import limit_text
    from fact.core.types import SUMMARY_MAX_BYTES, StepResult


@dataclass(frozen=True)
class AgentResult[A: BaseModel]:
    """An `Agent` step's result: its last session's step, and its answer parsed as the step's `answer` model."""

    step: StepResult
    answer: A | None = None
    skipped: bool = False  # the step needs a change and the run has none: no session ran, nothing was recorded

    @property
    def passed(self) -> bool:
        return self.step.outcome == StepOutcome.PASSED

    @property
    def outcome(self) -> StepOutcome:
        return self.step.outcome

    @property
    def summary(self) -> str:
        return self.step.summary


def session_failed(exc: ActivityError) -> StepResult:
    """Return the `failed_error` step of a session whose activity failed (timed out, interrupted twice, never started)."""
    summary = limit_text(f"the session failed: {exc.cause or exc}", SUMMARY_MAX_BYTES)
    return StepResult(outcome=StepOutcome.FAILED_ERROR, summary=summary)
