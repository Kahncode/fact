"""
`Standard` once CI is green: merge an `auto_merge` change set itself; else relabel it, tell a person, wait for the PRs.
"""

import pytest
from fact.core.activity_contract import (
    LABEL_CHANGE_SET,
    MERGE_CHANGE_SET,
    NOTIFY,
    RECORD_GATE_ANSWERED,
    RECORD_GATE_OPENED,
    REQUEST_REVIEW,
    TEARDOWN_WORKSPACE,
    WAIT_FOR_REVIEW,
)
from fact.core.activity_inputs import GateAnsweredInput, GateOpenedInput, NotifyInput
from fact.core.classification import ChangedPath, ClassifySignal
from fact.core.enums import NotificationType, RunOutcome, StepOutcome
from fact.core.gates import GateDecision
from fact.core.types import StepResult
from fact.sdk.change_set_flow import NOT_MERGED
from fact.sdk.review_wait import REVIEW_STAGE
from standard_fakes import FakeActivities
from standard_harness import STANDARD, change_set_states, finished, run_standard
from standard_inputs import PR, REPO
from standard_variants import OwnMerge, Rebased, Reviewed, ReviewsAmbiguous
from temporalio.client import WorkflowFailureError

SCHEMA = ClassifySignal(name="schema_change", paths=[ChangedPath(repo=REPO, path="core/migrations/0009.py")])

ENDS = [
    ("merged", GateDecision.APPROVE, StepOutcome.PASSED),
    ("closed", GateDecision.REJECT, StepOutcome.NEEDS_HUMAN),
]


@pytest.mark.parametrize(("state", "decision", "step_outcome"), ENDS)
async def test_run_succeeds_with_its_change_set_as_its_pr_ended_and_tears_down(
    state: str, decision: GateDecision, step_outcome: StepOutcome
) -> None:
    fakes = FakeActivities(pr_state=state, merges=False)
    result, _ = await run_standard(fakes, f"run-pr-{state}")

    assert (result.outcome, result.prs, result.summary) == (RunOutcome.SUCCEEDED, [PR], PR.url)
    assert finished(fakes) == RunOutcome.SUCCEEDED
    (change_set,) = result.outputs
    assert (change_set.output_type, change_set.state, change_set.change_set_prs()) == ("change_set", state, [PR])
    assert change_set_states(fakes) == ["open", state]
    assert len(fakes.of(TEARDOWN_WORKSPACE)) == 1
    (waited,) = fakes.of(WAIT_FOR_REVIEW)
    assert waited.prs == [PR]

    opened: GateOpenedInput = fakes.of(RECORD_GATE_OPENED)[-1]
    answered: GateAnsweredInput = fakes.of(RECORD_GATE_ANSWERED)[-1]
    assert (opened.stage_id, opened.stage, opened.attempt) == (REVIEW_STAGE, REVIEW_STAGE, 1)
    assert opened.details["prs"] == [PR.url]
    assert (answered.step_id, answered.decision, answered.outcome) == (
        f"step-{opened.gate_id}",
        decision,
        step_outcome,
    )
    assert answered.note == f"{PR.url}: {state}"
    assert answered.wait_seconds >= 0


async def test_prs_ready_comes_before_the_wait() -> None:
    fakes = FakeActivities(merges=False)
    await run_standard(fakes, "run-pr-order")

    names = [n for n, _ in fakes.calls]
    wait = names.index(WAIT_FOR_REVIEW)
    ready = next(
        i
        for i, (n, spec) in enumerate(fakes.calls)
        if n == NOTIFY and spec.notification_type == NotificationType.PRS_READY
    )
    assert names.index(RECORD_GATE_OPENED) < wait
    assert ready < wait


async def test_a_failed_wait_ends_its_step_and_fails_the_run() -> None:
    fakes = FakeActivities(broken=WAIT_FOR_REVIEW, merges=False)
    with pytest.raises(WorkflowFailureError):
        await run_standard(fakes, "run-pr-wait-broken")

    answered: GateAnsweredInput = fakes.of(RECORD_GATE_ANSWERED)[-1]
    assert (answered.stage_id, answered.decision, answered.outcome) == (
        REVIEW_STAGE,
        GateDecision.REJECT,
        StepOutcome.NEEDS_HUMAN,
    )
    assert "wait_for_review is broken" in answered.note
    assert finished(fakes) == RunOutcome.FAILED
    assert len(fakes.of(TEARDOWN_WORKSPACE)) == 1  # at the wait, whose branch holds every commit; none after it


def _prs_ready(fakes: FakeActivities) -> list[NotifyInput]:
    return [
        spec for name, spec in fakes.calls if name == NOTIFY and spec.notification_type == NotificationType.PRS_READY
    ]


async def test_an_auto_merge_change_set_is_merged_with_the_steps_method_and_no_one_is_asked() -> None:
    fakes = FakeActivities()
    result, _ = await run_standard(fakes, "run-auto-merge", workflow_cls=Rebased)

    assert (result.outcome, result.prs) == (RunOutcome.SUCCEEDED, [PR])
    assert finished(fakes) == RunOutcome.SUCCEEDED
    (merged,) = fakes.of(MERGE_CHANGE_SET)
    assert (merged.prs, merged.method) == ([PR], "rebase")
    assert not fakes.of(WAIT_FOR_REVIEW)
    assert not _prs_ready(fakes)
    assert not fakes.of(REQUEST_REVIEW)
    assert len(fakes.of(TEARDOWN_WORKSPACE)) == 1


@pytest.mark.parametrize(("forced", "route"), [(True, "human_review"), (False, "auto_merge")])
async def test_an_ambiguous_spec_forces_a_review_only_when_the_step_asks(*, forced: bool, route: str) -> None:
    ambiguous = {"title": "feat(widget): add the widget", "spec_ambiguous": True}
    fakes = FakeActivities(implement_script=[StepResult(outcome=StepOutcome.PASSED, outputs=ambiguous)])
    await run_standard(fakes, f"run-ambiguous-{forced}", workflow_cls=ReviewsAmbiguous if forced else STANDARD)

    (labeled,) = fakes.of(LABEL_CHANGE_SET)
    assert labeled.change_set.classification.route == route


async def test_a_refused_merge_falls_back_to_needs_review_and_notifies() -> None:
    fakes = FakeActivities(merges=False)
    result, _ = await run_standard(fakes, "run-merge-refused")

    first, relabel = fakes.of(LABEL_CHANGE_SET)
    assert first.change_set.classification.route == "auto_merge"
    assert relabel.change_set.classification.route == "human_review"
    assert relabel.change_set.classification.reasons == [fakes.merge_reason]
    (ready,) = _prs_ready(fakes)
    assert ready.review_reasons is not None
    assert fakes.merge_reason in ready.review_reasons
    names = [n for n, _ in fakes.calls]
    assert names.index(MERGE_CHANGE_SET) < names.index(NOTIFY) < names.index(WAIT_FOR_REVIEW)
    assert result.outcome == RunOutcome.SUCCEEDED  # the person merged it


async def test_a_slot_s_bare_refusal_shows_no_reason_of_an_earlier_merge() -> None:
    fakes = FakeActivities(merge_script=["out_of_date"])
    result, _ = await run_standard(fakes, "run-own-merge", workflow_cls=OwnMerge)

    assert len(fakes.of(MERGE_CHANGE_SET)) == 1
    assert fakes.of(LABEL_CHANGE_SET)[-1].change_set.classification.reasons == [NOT_MERGED]
    assert result.outcome == RunOutcome.SUCCEEDED  # the person merged it


async def test_auto_merge_off_relabels_for_review_without_merging() -> None:
    fakes = FakeActivities()
    result, _ = await run_standard(fakes, "run-auto-merge-off", workflow_cls=Reviewed)

    assert not fakes.of(MERGE_CHANGE_SET)
    assert fakes.of(LABEL_CHANGE_SET)[-1].change_set.classification.route == "human_review"
    assert len(_prs_ready(fakes)) == 1
    assert result.outcome == RunOutcome.SUCCEEDED  # the person merged it
