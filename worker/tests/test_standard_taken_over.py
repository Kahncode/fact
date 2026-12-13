"""
`Standard` on a task branch someone else pushed to during the run: it ends `needs_human` wherever it is.

A fresh workspace after a long wait, a CI poll, a review round: each reads the head, and a commit the run did not push
ends the run, naming it, the task held as for any `needs_human` end. A resumed branch's earlier commits are the run's own.
"""

import pytest
from fact.core.activity_contract import AGENT_STEP, MERGE_CHANGE_SET, NOTIFY, WAIT_FOR_CI, WAIT_FOR_REVIEW
from fact.core.enums import RunOutcome
from fact.core.review_inputs import Comment
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import issue_run_input
from standard_question_fakes import answer, blocked
from standard_variants import Reviewed
from test_standard_questions import AT

THEIRS = "theirs"


def _sessions(fakes: FakeActivities, prompt: str) -> list:
    return [s for s in fakes.of(AGENT_STEP) if s.prompt_name == prompt]


def _asked(remote_heads: list[str]) -> FakeActivities:
    """Return a run whose implement session asks on the issue, answered `continue`; each prepare reads `remote_heads`."""
    thread = [Comment(id=41, comment_type="comment", author="octo", body="@sofact-dev v2", created_at=AT)]
    return FakeActivities(
        implement_script=[blocked("v1 or v2?")],
        issue_answers=[thread],
        comments=thread,
        answers=[answer("continue", instructions="Use v2.")],
        gate_decisions=None,
        remote_heads=remote_heads,
    )


def _held(fakes: FakeActivities) -> bool:
    return "run-1:held" in [n.dedupe_key for n in fakes.of(NOTIFY)]


async def test_a_push_during_a_question_ends_the_run_when_the_next_step_prepares_its_workspace() -> None:
    fakes = _asked(["", THEIRS])  # not pushed at the start; someone pushed during the wait
    result, _ = await run_standard(fakes, "run-taken-wait", issue_run_input())

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert THEIRS in result.summary
    assert "octo" in result.summary  # who pushed
    assert "taken over" in result.summary
    assert _sessions(fakes, "answer") == []  # no step ran on the foreign commit
    assert len(_sessions(fakes, "implement")) == 1
    assert _held(fakes)


async def test_a_resumed_branch_s_earlier_commits_are_the_run_s_own() -> None:
    fakes = _asked(["earlier", "earlier"])  # a previous run's (or a person's) commit, there before this run
    fakes.ci_head = "earlier"  # its CI is read on it too: no new commit on a resumed branch whose work was done
    result, _ = await run_standard(fakes, "run-taken-resumed", issue_run_input())

    assert result.outcome == RunOutcome.SUCCEEDED
    assert all("earlier" in spec.own_heads for spec in fakes.of(WAIT_FOR_CI))


@pytest.mark.parametrize("ci_failures", [0, 1])
async def test_a_push_during_the_wait_for_ci_ends_the_run_green_or_red(ci_failures: int) -> None:
    fakes = FakeActivities(ci_head=THEIRS, ci_failures=ci_failures)
    result, _ = await run_standard(fakes, f"run-taken-ci-{ci_failures}", issue_run_input())

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert THEIRS in result.summary
    assert len(fakes.of(WAIT_FOR_CI)) == 1  # at the poll that read it
    assert _sessions(fakes, "fix_ci") == []
    assert not fakes.of(MERGE_CHANGE_SET)
    assert _held(fakes)


async def test_a_push_during_the_review_wait_ends_the_run_with_no_review() -> None:
    fakes = FakeActivities(foreign_head=True)
    result, _ = await run_standard(fakes, "run-taken-review", issue_run_input(), workflow_cls=Reviewed)

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert THEIRS in result.summary
    assert len(fakes.of(WAIT_FOR_REVIEW)) == 1
    assert not fakes.of(MERGE_CHANGE_SET)
    assert _sessions(fakes, "review_reply") == []
    assert _held(fakes)
