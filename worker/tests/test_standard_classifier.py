"""`Standard`'s classifier beside the classify session: its answer is kept and decides nothing, and it never fails a run."""

import pytest
from fact.core.activity_contract import LABEL_CHANGE_SET, SCRIPT_STEP, WAIT_FOR_REVIEW
from fact.core.classification import ClassifierAnswer
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.harness_protocol import MISSING_SECRETS_OUTPUT
from fact.core.types import StepResult
from standard_classifier_fakes import RATED_HIGH, scripted
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import REPO
from temporalio.exceptions import ApplicationError

KEY = "OPENROUTER_API_KEY"
LACKING = StepResult(outcome=StepOutcome.FAILED_ERROR, outputs={MISSING_SECRETS_OUTPUT: [KEY]})


@pytest.mark.parametrize(
    ("ended", "no_answer"),
    [
        (scripted(RATED_HIGH), ""),
        (scripted({"model": "acme/decider", "no_answer": "OpenRouter answered 429"}), "OpenRouter answered 429"),
        (scripted({**RATED_HIGH, "risk_confidence": 1.5}), "does not match ClassifierAnswer"),
        (scripted({"model": "acme/decider", "risk": "high"}), "does not match ClassifierAnswer"),
        (StepResult(outcome=StepOutcome.FAILED_ERROR, summary="timed out after 180 s"), "timed out after 180 s"),
        (StepResult(outcome=StepOutcome.NEEDS_HUMAN, summary="needs you (exit code 2)"), "needs you"),
        (ApplicationError("the runner is gone", non_retryable=True), "the runner is gone"),
        (LACKING, KEY),  # the run changed machine once it was asked
        (None, KEY),
    ],
    ids=["rated", "no-answer", "invalid", "partial", "timeout", "exit-2", "error", "key-gone", "no-key"],
)
async def test_the_route_is_the_sessions_whatever_the_classifier_answers(
    ended: StepResult | Exception | None, no_answer: str, request: pytest.FixtureRequest
) -> None:
    fakes = FakeActivities(classifier=ended)
    result, _ = await run_standard(fakes, f"run-classifier-{request.node.callspec.id}")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    assert not fakes.of(WAIT_FOR_REVIEW)
    (labeled,) = fakes.of(LABEL_CHANGE_SET)
    classification = labeled.change_set.classification
    assert (classification.route, classification.reasons) == ("auto_merge", [])
    assert no_answer in classification.classifier.no_answer
    assert bool(classification.classifier.no_answer) == bool(no_answer)
    started = fakes.of(SCRIPT_STEP)
    if ended is None:
        assert started == []
    else:
        (repo,) = started[0].input["repos"]
        assert (repo["full_name"], repo["base"], repo["head"]) == (REPO, "origin/main", "abc123")


async def test_a_relabel_after_a_refused_merge_keeps_the_classifiers_answers() -> None:
    fakes = FakeActivities(merge_script=["refused"], classifier=scripted(RATED_HIGH))
    await run_standard(fakes, "run-classifier-relabel")

    first, relabeled = (label.change_set.classification for label in fakes.of(LABEL_CHANGE_SET))
    assert (first.route, relabeled.route) == ("auto_merge", "human_review")
    assert relabeled.classifier == ClassifierAnswer.model_validate(RATED_HIGH)
    assert len(fakes.of(SCRIPT_STEP)) == 1
