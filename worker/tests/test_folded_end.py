"""A run's end names the folded step that ended it, fact's or a project's, and no folded step the run went on past."""

from contextlib import suppress

import pytest
from fact.core.activity_contract import OPEN_CHANGE_SET, PUSH_BRANCH, SCRIPT_STEP, UPDATE_CHANGE_SET
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.git_inputs import CheckpointResult
from fact.core.types import StepResult
from folded_workflows import FoldedSteps
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import DESCRIBED, MET
from standard_results import finished, finished_end
from temporalio.client import WorkflowFailureError

WARMED = StepResult(outcome=StepOutcome.PASSED)
NOT_WARMED = StepResult(outcome=StepOutcome.FAILED_ERROR, summary="no cache")
DESCRIPTION = StepResult(outcome=StepOutcome.PASSED, outputs={**DESCRIBED, "criteria": [MET]})
WARNED = CheckpointResult(recorded=True, warning="warning: the push failed")


@pytest.mark.parametrize(
    ("name", "fakes", "stage"),
    [
        ("script-failed", FakeActivities(classifier=NOT_WARMED), "warm"),
        ("script-raised", FakeActivities(classifier=WARMED, broken=SCRIPT_STEP), "warm"),
        ("push-raised", FakeActivities(classifier=WARMED, broken=PUSH_BRANCH), "push"),
        (
            "update-raised",
            FakeActivities(classifier=WARMED, redescribe_script=[DESCRIPTION], broken=UPDATE_CHANGE_SET),
            "describe_change",
        ),
        # `open_pr` ended it, right after a push that passed
        ("pr-raised", FakeActivities(classifier=WARMED, broken=OPEN_CHANGE_SET), None),
        # the implement step ended it, not the checkpoint that warned after it
        (
            "step-failed",
            FakeActivities(implement_outcome=StepOutcome.FAILED_ERROR, checkpoints=[WARNED]),
            None,
        ),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
async def test_the_end_names_the_folded_step_that_ended_the_run(
    name: str, fakes: FakeActivities, stage: str | None
) -> None:
    with suppress(WorkflowFailureError):  # a raised failure fails the workflow too, once its end is recorded
        await run_standard(fakes, f"run-folded-{name}", workflow_cls=FoldedSteps)

    assert finished(fakes) == RunOutcome.FAILED
    end = finished_end(fakes)
    assert (end and (end.stage, end.attempt, end.cause)) == (stage and (stage, 1, "not_passed"))
