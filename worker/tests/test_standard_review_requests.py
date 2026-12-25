"""`Standard` requests a PR's review once, the first time it says the PR is ready for a person."""

from fact.core.activity_contract import MERGE_CHANGE_SET, REQUEST_REVIEW
from fact.core.enums import RunOutcome
from fact.core.review_inputs import RequestReviewInput
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import KEY, PR, run_input
from standard_variants import LeftOpen, Reviewed


def _asked(fakes: FakeActivities) -> list[tuple[str | None, list[str]]]:
    specs: list[RequestReviewInput] = fakes.of(REQUEST_REVIEW)
    assert all(spec.pr == PR for spec in specs)
    return [(spec.task_key, spec.reviewers) for spec in specs]


def _run(run_id: str):  # noqa: ANN202 - a RunInput
    return run_input(run_id).model_copy(update={"reviewers": ["lead"]})


async def test_the_first_ask_is_the_tasks_and_a_change_request_asks_only_its_author_again() -> None:
    fakes = FakeActivities(review_script=["commented", "changes_requested", "merged"])
    await run_standard(fakes, "run-ask-rounds", _run("run-ask-rounds"), workflow_cls=Reviewed)

    assert _asked(fakes) == [(KEY, ["lead"]), (None, ["octo"])]


async def test_base_merges_after_an_approval_ask_no_one_again() -> None:
    fakes = FakeActivities(review_script=["approved"], ci_conflicts_after_approval=1, ci_failures_after_approval=1)
    await run_standard(fakes, "run-ask-sync", _run("run-ask-sync"), workflow_cls=Reviewed)

    assert fakes.of(MERGE_CHANGE_SET)
    assert _asked(fakes) == [(KEY, ["lead"])]


async def test_a_run_that_ends_with_its_change_set_open_asks() -> None:
    fakes = FakeActivities()
    result, _ = await run_standard(fakes, "run-ask-end", _run("run-ask-end"), workflow_cls=LeftOpen)

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "open")
    assert _asked(fakes) == [(KEY, ["lead"])]
