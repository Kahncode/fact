"""`Standard` with a CI job waiting for a deployment approval: a person's review, the merge held until it ran green."""

from datetime import UTC, datetime

from fact.core.activity_contract import (
    AGENT_STEP,
    LABEL_CHANGE_SET,
    MERGE_CHANGE_SET,
    NOTIFY,
    POST_COMMENT,
    RECORD_GATE_ANSWERED,
    RECORD_GATE_OPENED,
    WAIT_FOR_CI,
    WAIT_FOR_REVIEW,
)
from fact.core.enums import NotificationType, RunOutcome, StepOutcome
from fact.core.review_inputs import Comment
from fact.core.types import StepResult
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_pr_fakes import APPROVAL_RUN, APPROVAL_WAIT

REASON = f"`railway-plan` waits for your approval before this can merge: **Review deployments** on {APPROVAL_RUN}"
COMMENT = Comment(
    id=55,
    comment_type="review_comment",
    author="octo",
    body="Rename this",
    created_at=datetime(2026, 11, 27, tzinfo=UTC),
)


def _ready(fakes: FakeActivities) -> list[str]:
    return [n.body for n in fakes.of(NOTIFY) if n.notification_type == NotificationType.PRS_READY]


async def test_a_pending_deployment_approval_routes_to_review_under_merge_all_with_the_link() -> None:
    fakes = FakeActivities(ci_approval_waits=1, pr_state="merged")  # the person merges it themselves
    result, _ = await run_standard(fakes, "run-approval-review")  # `Standard` merges all

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    assert not fakes.of(MERGE_CHANGE_SET)  # never merged before the approval
    classification = fakes.of(LABEL_CHANGE_SET)[-1].change_set.classification
    assert classification.route == "human_review"  # `fact:needs-review`, `## Review` listing its reasons
    assert REASON in classification.reasons
    (ready,) = _ready(fakes)
    assert REASON in ready
    (waited,) = fakes.of(WAIT_FOR_REVIEW)
    assert [(a.pr.number, a.checks) for a in waited.awaiting_approval] == [(7, ["plan"])]


async def test_an_approved_pr_merges_once_the_approved_job_ran_green() -> None:
    fakes = FakeActivities(ci_approval_waits=2, review_script=["approved", "approval_settled"])
    result, _ = await run_standard(fakes, "run-approval-merge")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    names = [n for n, _ in fakes.calls]
    reviews = [i for i, n in enumerate(names) if n == WAIT_FOR_REVIEW]
    assert MERGE_CHANGE_SET not in names[: reviews[1]]  # the approval waited for the deployment's
    assert WAIT_FOR_CI in names[reviews[1] : names.index(MERGE_CHANGE_SET)]
    (pending,) = [c for c in fakes.of(POST_COMMENT) if c.key.startswith("approval_pending:")]
    assert APPROVAL_RUN in pending.body
    held = fakes.of(WAIT_FOR_REVIEW)[1]
    assert [pr.number for pr in held.held_approvals] == [7]
    opened = [g.details for g in fakes.of(RECORD_GATE_OPENED) if g.stage_id == "wait_for_review"][1]
    assert opened["awaiting_approval"] == [{**APPROVAL_WAIT, "pr": held.prs[0].url}]
    assert APPROVAL_RUN in opened["summary"]
    assert "Review, approve" not in opened["summary"]
    (asked,) = [n for n in fakes.of(NOTIFY) if n.notification_type == NotificationType.DEPLOYMENT_APPROVAL]
    assert (asked.link, "railway-plan" in asked.body) == (APPROVAL_RUN, True)
    ended = [g.details for g in fakes.of(RECORD_GATE_ANSWERED) if g.stage_id == "wait_for_review"][1]
    assert ended["approval_ended_prs"] == [f"{held.prs[0].repo}#7"]


async def test_a_job_waiting_again_on_the_same_head_is_notified_again() -> None:
    fakes = FakeActivities(ci_approval_waits=3, review_script=["approved", "approval_settled", "approval_settled"])
    result, _ = await run_standard(fakes, "run-approval-again")

    assert (result.outcome, result.outputs[0].state) == (RunOutcome.SUCCEEDED, "merged")
    first, again = [n for n in fakes.of(NOTIFY) if n.notification_type == NotificationType.DEPLOYMENT_APPROVAL]
    assert first.dedupe_key != again.dedupe_key  # the first was resolved when its job finished


async def test_a_red_job_after_its_approval_takes_the_ci_fix_path() -> None:
    fakes = FakeActivities(
        ci_approval_waits=1, ci_failures_after_settled=1, review_script=["approval_settled"], pr_state="merged"
    )
    result, _ = await run_standard(fakes, "run-approval-red")

    assert result.outcome == RunOutcome.SUCCEEDED
    names = [n for n, _ in fakes.calls]
    settled = names.index(WAIT_FOR_REVIEW)
    fixes = [s for s in fakes.of(AGENT_STEP) if s.stage_id == "fix_ci"]
    assert len(fixes) == 1
    assert AGENT_STEP in names[settled:]
    assert not fakes.of(MERGE_CHANGE_SET)  # still a person's review


async def test_changes_requested_after_an_approval_held_for_a_deployment_drop_that_approval() -> None:
    fakes = FakeActivities(
        ci_approval_waits=2,  # the change set's CI, then the approved PR's
        review_script=["approved", "changes_requested", "approval_settled"],
        comments=[COMMENT],
        pr_state="merged",  # the person merges it themselves
    )
    outputs = {"status": "done", "decision": "reply", "replies": [{"comment_id": 55, "body": "Sure."}]}
    fakes.review_reply = [StepResult(outcome=StepOutcome.PASSED, summary="reply", outputs=outputs)]
    result, _ = await run_standard(fakes, "run-approval-then-changes")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert not fakes.of(MERGE_CHANGE_SET)  # the deployment ran green, but the PR waits for a new approval
