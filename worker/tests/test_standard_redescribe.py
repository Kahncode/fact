"""`Standard` describes the change again from its final diff once CI is green, and holds one with an unmet criterion."""

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    CLASSIFY_SIGNALS,
    DESCRIBE_CHANGE_SET,
    LABEL_CHANGE_SET,
    MERGE_CHANGE_SET,
    NOTIFY,
    OPEN_CHANGE_SET,
    POST_COMMENT,
    PUSH_BRANCH,
    RECORD_STEP_OUTCOME,
    UPDATE_CHANGE_SET,
    WAIT_FOR_CI,
)
from fact.core.classification import ChangedPath, ClassifySignal
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.types import StepResult
from standard_fakes import FakeActivities
from standard_harness import agent_sessions, run_standard
from standard_inputs import DESCRIBED, MET, REPLY, REPO, UNMET
from standard_variants import Reviewed
from temporalio.client import WorkflowFailureError

FIXED = {**UNMET, "met": True, "evidence": "README names the widget"}


def _passed(outputs: dict) -> StepResult:
    return StepResult(outcome=StepOutcome.PASSED, outputs=outputs)


def _described(*criteria: dict, **answer: object) -> StepResult:
    return _passed({**DESCRIBED, "criteria": list(criteria), **answer})


def _names(fakes: FakeActivities) -> list[str]:
    return [name for name, _ in fakes.calls]


async def test_the_pr_describes_the_final_diff_once_review_and_ci_fixes_changed_it() -> None:
    implemented = {"title": "feat(widget): v1", "summary": "Moves to 1.0.", "assumptions": ["Blue.", "Round."]}
    fakes = FakeActivities(
        implement_script=[_passed(implemented)],
        review=_passed({"criteria": [MET, UNMET], "findings": []}),  # `address` then fixes it
        ci_failures=1,
        redescribe_script=[_described(MET, FIXED, assumptions=["Round."])],
    )
    result, _ = await run_standard(fakes, "run-redescribe")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    opened, _, final = fakes.of(DESCRIBE_CHANGE_SET)  # the PR opened, the CI fix pushed, the change described again
    assert (opened.title, opened.assumptions) == ("feat(widget): v1", ["Blue.", "Round."])
    assert (final.title, final.summary) == (DESCRIBED["title"], DESCRIBED["summary"])
    assert (final.assumptions, [c.model_dump() for c in final.criteria]) == (["Round."], [MET, FIXED])
    (updated,) = fakes.of(UPDATE_CHANGE_SET)
    assert updated.change_set.title == DESCRIBED["title"]
    assert updated.change_set.body.startswith(DESCRIBED["summary"])
    names = _names(fakes)
    last_ci = len(names) - 1 - names[::-1].index(WAIT_FOR_CI)
    assert last_ci < names.index(UPDATE_CHANGE_SET) < names.index(CLASSIFY_SIGNALS)
    assert PUSH_BRANCH not in names[last_ci:]
    classify = fakes.of(AGENT_STEP)[-1].context
    assert f"- met: {UNMET['text']}" in classify
    assert "NOT met" not in classify
    assert "Blue." not in classify


async def test_the_update_of_the_prs_text_is_part_of_the_step_that_described_the_change() -> None:
    described = _described(MET, assumptions=[]).model_copy(update={"step_id": "step-describe"})
    fakes = FakeActivities(ci_failures=1, redescribe_script=[described], update_warning="a secret was scrubbed")
    await run_standard(fakes, "run-redescribe-step")

    assert [spec.attempt for spec in fakes.of(OPEN_CHANGE_SET)] == [1, 2]  # one per push, none for the update
    assert len(fakes.of(PUSH_BRANCH)) == 2  # noqa: PLR2004
    (updated,) = fakes.of(UPDATE_CHANGE_SET)
    assert updated.step_id == "step-describe"
    (recorded,) = fakes.of(RECORD_STEP_OUTCOME)
    assert (recorded.step_id, recorded.outcome) == ("step-describe", None)
    assert [pr["number"] for pr in recorded.outputs["prs"]] == [pr.number for pr in updated.prs]
    assert recorded.outputs["warning"] == "a secret was scrubbed"
    assert recorded.outputs["title"] == DESCRIBED["title"]  # beside what the session answered


async def test_a_failed_update_of_the_prs_text_fails_the_step_that_described_the_change() -> None:
    described = _described(MET).model_copy(update={"step_id": "step-describe"})
    fakes = FakeActivities(redescribe_script=[described], broken=UPDATE_CHANGE_SET)
    with pytest.raises(WorkflowFailureError):
        await run_standard(fakes, "run-redescribe-broken")

    (recorded,) = fakes.of(RECORD_STEP_OUTCOME)
    assert (recorded.step_id, recorded.outcome) == ("step-describe", StepOutcome.FAILED_ERROR)
    assert "update_change_set is broken" in recorded.outputs["error"]
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1


async def test_an_unmet_criterion_waits_for_a_person_under_merge_all_and_names_it() -> None:
    fakes = FakeActivities(redescribe_script=[_described(MET, UNMET)])
    result, _ = await run_standard(fakes, "run-unmet")

    assert result.outputs[0].data["merge_review"] == "human_review"  # a person merged it
    assert not fakes.of(MERGE_CHANGE_SET)
    (labeled,) = fakes.of(LABEL_CHANGE_SET)
    classification = labeled.change_set.classification
    assert (classification.route, classification.risk) == ("human_review", "low")
    (reason,) = classification.reasons
    assert UNMET["text"] in reason
    (ready,) = [n for n in fakes.of(NOTIFY) if n.notification_type == "prs_ready"]
    assert UNMET["text"] in str(ready.model_dump())


async def test_a_rework_describes_the_change_again_and_settles_the_reason_it_fixed() -> None:
    schema = ClassifySignal(name="schema_change", paths=[ChangedPath(repo=REPO, path="migrations/0009.py")])
    fakes = FakeActivities(
        signals=[schema],
        redescribe_script=[_described(UNMET), _described(FIXED, title="feat(widget): reworked")],
        review_script=["changes_requested", "merged"],
        review_reply=[_passed({**REPLY, "decision": "implement"})],
    )
    await run_standard(fakes, "run-redescribe-rework", workflow_cls=Reviewed)

    first, second = fakes.of(UPDATE_CHANGE_SET)
    assert first.change_set.classification is None
    assert second.change_set.title == "feat(widget): reworked"
    (reason,) = second.change_set.classification.reasons  # the unmet criterion's is gone, the others stay
    assert "migrations/0009.py" in reason
    asks = [str(n.model_dump()) for n in fakes.of(NOTIFY) if n.notification_type == "prs_ready"]
    assert [UNMET["text"] in ask for ask in asks] == [True, False]
    assert len(fakes.of(CLASSIFY_SIGNALS)) == 1


@pytest.mark.parametrize(
    ("answer", "changed", "why"),
    [
        (_described(MET), [{REPO: ["src/widget.py"]}], "src/widget.py"),  # it wrote: undone, its answer dropped
        (_described(MET, title=" "), [], "valid structured answer"),
    ],
    ids=["changed-a-file", "invalid"],
)
async def test_without_a_usable_answer_the_text_stays_and_a_review_is_asked(
    answer: StepResult, changed: list, why: str, request: pytest.FixtureRequest
) -> None:
    fakes = FakeActivities(redescribe_script=[answer], changed_read_only=changed)
    result, _ = await run_standard(fakes, f"run-redescribe-{request.node.callspec.id}")

    assert result.outputs[0].state == "merged"
    opened, final = fakes.of(DESCRIBE_CHANGE_SET)
    assert (final.title, final.summary) == (opened.title, opened.summary)
    (labeled,) = fakes.of(LABEL_CHANGE_SET)
    assert labeled.change_set.classification.route == "human_review"
    (comment,) = fakes.of(POST_COMMENT)  # merged under `merge_all`, the owner told
    assert why in comment.body


@pytest.mark.parametrize(("sync", "sessions"), [(["merged"], 1), (["conflicted", "merged"], 2)])
async def test_only_a_base_merge_that_changed_the_code_describes_again(sync: list[str], sessions: int) -> None:
    fakes = FakeActivities(merge_script=["out_of_date"], sync_script=sync)
    await run_standard(fakes, f"run-redescribe-base-{sessions}")

    assert len([s for s in agent_sessions(fakes) if s[0] == "describe_change"]) == sessions


async def test_a_ci_fix_after_an_approval_is_described_before_the_merge() -> None:
    fakes = FakeActivities(review_script=["approved"], ci_failures_after_approval=1)
    await run_standard(fakes, "run-redescribe-approved", workflow_cls=Reviewed)

    assert len(fakes.of(UPDATE_CHANGE_SET)) == 2  # noqa: PLR2004
    names = _names(fakes)
    assert len(names) - 1 - names[::-1].index(UPDATE_CHANGE_SET) < names.index(MERGE_CHANGE_SET)
