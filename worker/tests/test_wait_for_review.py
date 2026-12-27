"""
wait_for_review against a mocked GitHub API.

Merges and closes, approvals on any commit, unhandled change requests, comment reviews and settled deployment approvals
(only maintainers counting, and the replies to outsiders: `test_wait_for_review_outsiders.py`).
"""

from datetime import UTC, datetime

import pytest
from fact.core.review_inputs import AwaitedApproval
from wait_for_review_env import CLOSED, HEAD, MERGED, OPEN, FakeGitHub, _event_types, _note, _pr, _review, _wait


async def test_open_then_merged_on_the_current_head() -> None:
    fake = FakeGitHub(polls={7: [OPEN, OPEN, MERGED]})
    (event,) = await _wait(fake, [_pr(7)])
    assert (event.review_event_type, event.pr.head_sha) == ("merged", HEAD)
    assert fake.seen == [7, 7, 7]


async def test_a_round_returns_every_pr_it_found_an_event_on() -> None:
    fake = FakeGitHub(polls={7: [OPEN, MERGED], 8: [OPEN, OPEN, CLOSED]})
    assert _event_types(await _wait(fake, [_pr(7), _pr(8)])) == [(7, "merged")]


async def test_a_head_the_run_did_not_push_is_returned_before_any_review() -> None:
    fake = FakeGitHub(
        polls={7: [{**OPEN, "head": {"sha": HEAD, "ref": "fact/gh-7"}}]}, reviews={7: [_review(1, "APPROVED")]}
    )
    (event,) = await _wait(fake, [_pr(7)], own=("head1",))
    assert (event.review_event_type, event.review_id, event.pr.head_sha) == ("taken_over", None, HEAD)
    assert event.head is not None
    assert (event.head.branch, event.head.author) == ("fact/gh-7", "Pat Maintainer")  # git's name: no GitHub login


async def test_a_head_the_run_pushed_lets_the_review_through() -> None:
    fake = FakeGitHub(polls={7: [OPEN]}, reviews={7: [_review(1, "APPROVED")]})
    (event,) = await _wait(fake, [_pr(7)], own=("head1", HEAD))
    assert (event.review_event_type, event.review_id) == ("approved", 1)


async def test_the_latest_approval_counts_on_any_commit_and_supersedes_the_earlier_ones() -> None:
    reviews = [_review(1, "APPROVED"), _review(2, "APPROVED", login="carol"), _review(3, "APPROVED", commit="head1")]
    fake = FakeGitHub(polls={7: [OPEN]}, reviews={7: reviews})
    (event,) = await _wait(fake, [_pr(7)], (2,))
    assert (event.review_id, event.commit_id, event.pr.head_sha) == (3, "head1", HEAD)
    assert event.older_approvals == [1]  # marked handled with it: never a second merge attempt


async def test_a_change_request_is_returned_once_and_an_approval_must_come_after_it() -> None:
    reviews = [_review(1, "APPROVED"), _review(2, "CHANGES_REQUESTED", login="carol")]
    fake = FakeGitHub(polls={7: [OPEN]}, reviews={7: reviews})
    (event,) = await _wait(fake, [_pr(7)])
    assert (event.review_event_type, event.review_id, event.reviewer) == ("changes_requested", 2, "carol")

    handled = FakeGitHub(polls={7: [OPEN, CLOSED]}, reviews={7: reviews})
    assert _event_types(await _wait(handled, [_pr(7)], (2,))) == [(7, "closed")]  # approval 1 came before it

    accepted = FakeGitHub(polls={7: [OPEN]}, reviews={7: [*reviews, _review(3, "APPROVED", login="carol")]})
    (event,) = await _wait(accepted, [_pr(7)], (2,))
    assert (event.review_event_type, event.review_id) == ("approved", 3)


async def test_on_a_reused_pr_reviews_from_before_the_run_are_ignored() -> None:
    old = _review(1, "CHANGES_REQUESTED", at="2026-10-01T10:00:00Z")  # an earlier run answered it
    reviews = [old, _review(2, "APPROVED", at="2026-10-02T10:00:00Z")]
    started = datetime(2026, 11, 1, tzinfo=UTC)
    stale = FakeGitHub(polls={7: [OPEN, CLOSED]}, reviews={7: reviews})
    assert _event_types(await _wait(stale, [_pr(7)], since=started)) == [(7, "closed")]

    fresh = FakeGitHub(polls={7: [OPEN]}, reviews={7: [*reviews, _review(3, "CHANGES_REQUESTED")]})
    (event,) = await _wait(fresh, [_pr(7)], since=started)
    assert (event.review_event_type, event.review_id) == ("changes_requested", 3)


async def test_a_transient_error_only_skips_a_poll() -> None:
    fake = FakeGitHub(polls={7: [None, None, CLOSED]})
    assert _event_types(await _wait(fake, [_pr(7)])) == [(7, "closed")]


def _commented(review_id: int, body: str = "Why this name?", login: str = "octo") -> dict:
    return {**_review(review_id, "COMMENTED", login=login), "body": body}


async def test_a_maintainers_comment_review_is_returned_once_with_a_body_or_inline_comments() -> None:
    reviews = [_commented(1, body=""), _commented(2, body=""), _commented(3)]  # 1 has no comment of its own
    comments = {"/pulls/7/comments": [_note(11, "octo", pull_request_review_id=2)]}
    fake = FakeGitHub(polls={7: [OPEN]}, reviews={7: reviews}, comments=comments)
    (event,) = await _wait(fake, [_pr(7)])
    assert (event.review_event_type, event.review_id, event.reviewer) == ("commented", 2, "octo")
    (event,) = await _wait(fake, [_pr(7)], (2,))
    assert (event.review_event_type, event.review_id) == ("commented", 3)

    fake.polls[7] = [OPEN, CLOSED]
    assert _event_types(await _wait(fake, [_pr(7)], (2, 3))) == [(7, "closed")]


async def test_a_change_request_comes_before_a_comment_review_and_takes_in_the_older_ones() -> None:
    reviews = [_commented(1), _review(2, "CHANGES_REQUESTED"), _commented(3, login="carol")]
    fake = FakeGitHub(polls={7: [OPEN]}, reviews={7: reviews})
    (event,) = await _wait(fake, [_pr(7)])
    assert (event.review_event_type, event.review_id) == ("changes_requested", 2)
    (event,) = await _wait(fake, [_pr(7)], (2,))
    assert (event.review_event_type, event.review_id) == ("commented", 3)  # 1 was the change request's to answer


async def test_an_approval_overtakes_the_comment_reviews_before_it() -> None:
    reviews = [_commented(1), _review(2, "APPROVED"), _commented(3, login="carol")]
    fake = FakeGitHub(polls={7: [OPEN]}, reviews={7: reviews})
    (event,) = await _wait(fake, [_pr(7)])
    assert (event.review_event_type, event.review_id, event.overtaken_comments) == ("approved", 2, [1])


async def test_an_outsiders_comment_review_starts_nothing_and_gets_the_outsider_reply() -> None:
    fake = FakeGitHub(polls={7: [OPEN, CLOSED]}, reviews={7: [_commented(1, login="mallory")]})
    assert _event_types(await _wait(fake, [_pr(7)])) == [(7, "closed")]
    ((_, body),) = fake.writes
    assert body.endswith("<!-- fact:ignored 1 -->")


def _plan(status: str, conclusion: str | None = None) -> dict:
    return {"id": 7, "name": "plan", "status": status, "conclusion": conclusion, "app": {"slug": "github-actions"}}


async def test_a_job_that_waited_for_its_deployment_approval_settles_once_it_finished() -> None:
    fake = FakeGitHub(
        polls={7: [OPEN]}, check_runs=[[_plan("waiting")], [_plan("in_progress")], [_plan("completed", "success")]]
    )
    awaiting = AwaitedApproval(pr=_pr(7), checks=["plan"])
    events = await _wait(fake, [_pr(7)], awaiting=(awaiting,))

    assert _event_types(events) == [(7, "approval_settled")]
    assert fake.check_runs == [[_plan("completed", "success")]]  # not while it waited, nor while it ran


async def test_a_review_comes_before_a_settled_approval() -> None:
    fake = FakeGitHub(polls={7: [OPEN]}, reviews={7: [_review(1, "APPROVED")]}, check_runs=[[_plan("completed")]])
    events = await _wait(fake, [_pr(7)], awaiting=(AwaitedApproval(pr=_pr(7), checks=["plan"]),))

    assert _event_types(events) == [(7, "approved")]


@pytest.mark.parametrize(
    ("held_head", "extra", "expected"),
    [
        (HEAD, [], "approval_settled"),  # the second approval of the held head is no event
        (HEAD, [_review(2, "COMMENTED") | {"body": "why?"}], "commented"),  # nor does it overtake a comment
        (HEAD, [_review(2, "CHANGES_REQUESTED")], "changes_requested"),
        ("head1", [], "approved"),  # held on an older head
    ],
)
async def test_an_approval_of_a_head_held_for_a_deployment_is_not_taken_twice(
    held_head: str, extra: list[dict], expected: str
) -> None:
    reviews = [*extra, _review(3, "APPROVED", at="2026-11-02T11:00:00Z")]
    fake = FakeGitHub(polls={7: [OPEN]}, reviews={7: reviews}, check_runs=[[_plan("completed", "success")]])
    held = _pr(7).model_copy(update={"head_sha": held_head})
    awaiting = (AwaitedApproval(pr=held, checks=["plan"]),)

    events = await _wait(fake, [_pr(7)], awaiting=awaiting, held=(held,))

    assert _event_types(events) == [(7, expected)]
