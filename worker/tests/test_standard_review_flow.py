"""`Standard` waiting for review: an approval merges, changes requested get a round, a Comment review a reply-only one."""

from datetime import UTC, datetime

import pytest
from fact.core.activity_contract import (
    AGENT_STEP,
    CHECKPOINT,
    CLASSIFY_SIGNALS,
    MERGE_CHANGE_SET,
    NOTIFY,
    OPEN_CHANGE_SET,
    POST_COMMENT,
    POST_REPLIES,
    RECORD_GATE_ANSWERED,
    RECORD_STEP_OUTCOME,
    REQUEST_REVIEW,
    SYNC_BASE,
    WAIT_FOR_CI,
    WAIT_FOR_REVIEW,
)
from fact.core.enums import RunEndCause, RunOutcome, StepOutcome
from fact.core.review_inputs import Comment
from fact.core.run_end import RunEnd
from fact.core.types import StepResult
from fact.worker.loader import sandbox_runner
from standard_fakes import FakeActivities
from standard_harness import agent_sessions, finished, run_standard
from standard_inputs import PR, REPO
from standard_results import finished_end
from standard_variants import Reviewed
from temporalio.client import WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer

COMMENT = Comment(
    id=55,
    comment_type="review_comment",
    author="octo",
    body="Rename this",
    created_at=datetime(2026, 11, 27, tzinfo=UTC),
)
LONG = COMMENT.model_copy(update={"body": "Rename this. " + "Because: " * 1110})  # 10,003 characters
REPLIES = [{"comment_id": 55, "body": "Will do."}]


def _reply(decision: str, instructions: str = "") -> StepResult:
    outputs = {"status": "done", "decision": decision, "replies": REPLIES, "instructions": instructions}
    return StepResult(outcome=StepOutcome.PASSED, summary=decision, outputs=outputs)


def _names(fakes: FakeActivities) -> list[str]:
    return [n for n, _ in fakes.calls]


async def test_an_approval_waits_for_ci_on_its_head_and_merges_with_the_steps_method_though_auto_merge_is_off() -> None:
    fakes = FakeActivities(review_script=["approved"])
    result, _ = await run_standard(fakes, "run-approved", workflow_cls=Reviewed)

    assert (result.outcome, finished(fakes)) == (RunOutcome.SUCCEEDED, RunOutcome.SUCCEEDED)
    (merged,) = fakes.of(MERGE_CHANGE_SET)
    assert (merged.prs, merged.method) == ([PR], "rebase")
    assert result.outputs[0].data["merge_review"] == "human_review"  # fact merged it, after a maintainer approved
    names = _names(fakes)
    first_wait = names.index(WAIT_FOR_REVIEW)
    assert WAIT_FOR_CI in names[first_wait : names.index(MERGE_CHANGE_SET)]  # CI read again on the approved head


async def test_an_approval_holds_through_a_ci_fix_and_base_merges_and_the_merge_says_what_fact_pushed() -> None:
    fakes = FakeActivities(
        review_script=["approved"], ci_failures_after_approval=1, merge_script=["out_of_date", "out_of_date"]
    )
    result, _ = await run_standard(fakes, "run-approved-fixed", workflow_cls=Reviewed)

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    names = _names(fakes)
    assert names.index(MERGE_CHANGE_SET) < names.index(
        WAIT_FOR_REVIEW, names.index(WAIT_FOR_REVIEW) + 1
    )  # one approval
    assert len(fakes.of(SYNC_BASE)) == 2  # noqa: PLR2004
    merged = fakes.of(MERGE_CHANGE_SET)[-1].prs[0]
    (comment,) = fakes.of(POST_COMMENT)
    assert f"compare/{PR.head_sha}...{merged.head_sha}" in comment.body


async def test_an_approved_pr_still_out_of_date_after_its_base_merges_ends_the_run_needs_human() -> None:
    fakes = FakeActivities(  # 3 conflicts CI saw and 2 merges refused out of date share one budget of 5
        review_script=["approved"], ci_conflicts_after_approval=3, merge_script=["out_of_date"] * 3
    )
    result, _ = await run_standard(fakes, "run-approved-stale", workflow_cls=Reviewed)

    assert (result.outcome, [pr.number for pr in result.prs]) == (RunOutcome.NEEDS_HUMAN, [PR.number])
    assert len(fakes.of(SYNC_BASE)) == 5  # `max_approved_syncs`  # noqa: PLR2004
    assert finished_end(fakes) == RunEnd(stage="sync_base", attempt=5, limit=5, cause=RunEndCause.OUT_OF_ATTEMPTS)


@pytest.mark.parametrize("review_event_type", ["approved", "changes_requested"])
async def test_a_head_fact_did_not_push_ends_the_run_needs_human_before_it_acts(review_event_type: str) -> None:
    fakes = FakeActivities(review_script=[review_event_type], foreign_head=True)
    result, _ = await run_standard(fakes, f"run-foreign-{review_event_type}", workflow_cls=Reviewed)

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert finished_end(fakes) is None  # `needs_human(summary)` without `end`: the run records none
    assert not fakes.of(MERGE_CHANGE_SET)
    assert not [s for s in agent_sessions(fakes) if s[2] == "review_reply"]


async def test_a_push_landing_between_fact_s_push_and_its_read_of_the_pr_is_foreign() -> None:
    fakes = FakeActivities(review_script=["approved"], read_head="theirs")
    result, _ = await run_standard(fakes, "run-foreign-read", workflow_cls=Reviewed)

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert not fakes.of(MERGE_CHANGE_SET)


async def test_an_approved_pr_not_merged_tells_a_person_why_and_waits() -> None:
    fakes = FakeActivities(review_script=["approved", "closed"], merges=False)
    result, _ = await run_standard(fakes, "run-approved-refused", workflow_cls=Reviewed)

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "closed")
    (told,) = [n for n in fakes.of(NOTIFY) if n.dedupe_key == "run-1:merge_refused:101"]
    assert told.title.endswith(f"PR #{PR.number} is approved, but was not merged")
    assert fakes.merge_reason in told.body


async def test_changes_requested_get_one_reply_round_then_a_new_review_request() -> None:
    fakes = FakeActivities(review_script=["changes_requested", "merged"], comments=[LONG])
    fakes.review_reply = [_reply("reply")]
    result, _ = await run_standard(fakes, "run-reply", workflow_cls=Reviewed)

    assert result.outcome == RunOutcome.SUCCEEDED
    replies = [s for s in agent_sessions(fakes) if s[2] == "review_reply"]
    assert replies == [("review_reply", 1, "review_reply")]
    (session,) = [s for s in fakes.of(AGENT_STEP) if s.prompt_name == "review_reply"]
    assert LONG.body in session.context  # a long comment is never cut
    (posted,) = fakes.of(POST_REPLIES)
    assert ([r.model_dump() for r in posted.replies], posted.comments) == (REPLIES, [LONG])
    _, requested = fakes.of(REQUEST_REVIEW)  # after the run's first request
    assert (requested.pr, requested.reviewers) == (PR, ["octo"])
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1  # `reply` pushes nothing
    first, second = fakes.of(WAIT_FOR_REVIEW)
    assert (first.handled_reviews, second.handled_reviews) == ([], [101])  # the review is never handled again
    assert first.reviews_since is not None  # a reused PR's reviews from before the run are not answered again
    asks = [n.dedupe_key for n in fakes.of(NOTIFY) if n.notification_type == "prs_ready"]
    assert asks == ["run-1:prs_ready", "run-1:prs_ready:2"]  # review asked again: a notification of its own


async def test_implement_runs_the_chain_again_on_the_same_pr_without_classifying() -> None:
    fakes = FakeActivities(review_script=["changes_requested", "merged"], comments=[COMMENT])
    fakes.review_reply = [_reply("implement", "Rename `widget` to `gadget`.")]
    result, history = await run_standard(fakes, "run-rework", workflow_cls=Reviewed)

    assert result.outcome == RunOutcome.SUCCEEDED
    names = _names(fakes)
    after = names[names.index(POST_REPLIES) :]
    assert CLASSIFY_SIGNALS not in after
    assert after.index(OPEN_CHANGE_SET) < after.index(WAIT_FOR_CI) < after.index(REQUEST_REVIEW)  # asked again
    reply_at = next(i for i, s in enumerate(fakes.of(AGENT_STEP)) if s.prompt_name == "review_reply")
    rework = [s.prompt_name for s in fakes.of(AGENT_STEP)[reply_at + 1 :]]
    assert rework == ["implement", "review", "learn", "describe_change"]
    implement = fakes.of(AGENT_STEP)[reply_at + 1]
    assert implement.context.startswith("## Review round")
    assert "Rename `widget` to `gadget`." in implement.context
    assert "Rename this" in implement.context
    assert len(fakes.of(OPEN_CHANGE_SET)) == 2  # pushed to the same PR  # noqa: PLR2004

    replayed = WorkflowHistory.from_json("run-rework", history.to_json())
    replayer = Replayer(workflows=[Reviewed], data_converter=pydantic_data_converter, workflow_runner=sandbox_runner())
    await replayer.replay_workflow(replayed)


async def test_a_blocked_review_reply_ends_the_run_needs_human_with_its_pr() -> None:
    blocked = StepResult(outcome=StepOutcome.NEEDS_HUMAN, summary="would change a merged repository")
    fakes = FakeActivities(review_script=["changes_requested"])
    fakes.review_reply = [blocked]
    result, _ = await run_standard(fakes, "run-reply-blocked", workflow_cls=Reviewed)

    assert (result.outcome, result.prs) == (RunOutcome.NEEDS_HUMAN, [PR])
    assert not fakes.of(POST_REPLIES)
    assert len(fakes.of(REQUEST_REVIEW)) == 1  # the run's first request alone


async def test_a_review_reply_that_changed_the_workspace_is_refused_posts_nothing_and_ends_the_run() -> None:
    outside = {REPO: ["src/widget.py"]}
    reply = _reply("implement", "Rename `widget` to `gadget`.")
    fakes = FakeActivities(review_script=["changes_requested"], comments=[COMMENT], changed_read_only=[{}, outside])
    fakes.review_reply = [reply.model_copy(update={"step_id": "step-reply"})]
    result, _ = await run_standard(fakes, "run-reply-refused", workflow_cls=Reviewed)

    assert result.outcome == RunOutcome.FAILED
    (corrected,) = fakes.of(RECORD_STEP_OUTCOME)
    assert (corrected.step_id, corrected.outcome) == ("step-reply", StepOutcome.FAILED_ERROR)
    assert corrected.outputs["outside_paths"] == outside
    assert [s for _, _, s in agent_sessions(fakes)].count("implement") == 1  # no rework
    assert not fakes.of(POST_REPLIES)
    assert len(fakes.of(REQUEST_REVIEW)) == 1
    assert fakes.of(CHECKPOINT)[-1].read_only


async def test_a_review_reply_that_changed_nothing_checkpoints_read_only_and_records_nothing() -> None:
    fakes = FakeActivities(review_script=["changes_requested", "merged"], comments=[COMMENT])
    fakes.review_reply = [_reply("reply")]
    await run_standard(fakes, "run-reply-read-only", workflow_cls=Reviewed)

    reply_at = next(i for i, (n, s) in enumerate(fakes.calls) if n == AGENT_STEP and s.prompt_name == "review_reply")
    limited = next(s for n, s in fakes.calls[reply_at:] if n == CHECKPOINT)
    assert (limited.read_only, limited.allowed_paths, limited.since_trees) == (True, [], {REPO: "tree"})
    assert not fakes.of(RECORD_STEP_OUTCOME)
    assert len(fakes.of(POST_REPLIES)) == 1


async def test_a_comment_review_gets_a_reply_only_round_and_the_pr_waits_again() -> None:
    fakes = FakeActivities(review_script=["commented", "changes_requested", "merged"], comments=[COMMENT])
    fakes.review_reply = [_reply("reply"), _reply("implement", "Rename `widget` to `gadget`.")]
    result, _ = await run_standard(fakes, "run-commented", workflow_cls=Reviewed)

    assert result.outcome == RunOutcome.SUCCEEDED
    first_reply, second_reply = [s for s in fakes.of(AGENT_STEP) if s.prompt_name == "review_reply"]
    assert "Comment review" in first_reply.context
    assert "Comment review" not in second_reply.context
    _, second, third = fakes.of(WAIT_FOR_REVIEW)
    assert (second.handled_reviews, third.handled_reviews) == ([101], [101, 102])  # never answered twice
    names = _names(fakes)
    between = names[names.index(WAIT_FOR_REVIEW) : names.index(WAIT_FOR_REVIEW, names.index(WAIT_FOR_REVIEW) + 1)]
    assert POST_REPLIES in between
    assert OPEN_CHANGE_SET not in between  # the Comment round pushes nothing
    assert REQUEST_REVIEW not in between
    _, requested = fakes.of(REQUEST_REVIEW)  # again only after the review requesting changes
    assert requested.reviewers == ["octo"]
    asks = [n.dedupe_key for n in fakes.of(NOTIFY) if n.notification_type == "prs_ready"]
    assert asks == ["run-1:prs_ready", "run-1:prs_ready:2"]  # none for the Comment round
    assert len(fakes.of(OPEN_CHANGE_SET)) == 2  # the later review's `implement` pushed  # noqa: PLR2004
    waits = [g for g in fakes.of(RECORD_GATE_ANSWERED) if g.stage_id == WAIT_FOR_REVIEW]
    assert [w.outcome for w in waits] == [StepOutcome.PASSED, StepOutcome.NEEDS_HUMAN, StepOutcome.PASSED]
    events = [w.details["review_event_types"] for w in waits]  # what tells the API a Comment round answers no review
    assert events == [["commented"], ["changes_requested"], ["merged"]]


async def test_a_comment_review_s_session_deciding_implement_is_refused_and_ends_the_run() -> None:
    fakes = FakeActivities(review_script=["commented"], comments=[COMMENT])
    fakes.review_reply = [_reply("implement", "Rename it.")]
    result, _ = await run_standard(fakes, "run-commented-implement", workflow_cls=Reviewed)

    assert (result.outcome, result.prs) == (RunOutcome.FAILED, [PR])  # the decision is not one offered
    assert not fakes.of(POST_REPLIES)
    assert len(fakes.of(OPEN_CHANGE_SET)) == 1
