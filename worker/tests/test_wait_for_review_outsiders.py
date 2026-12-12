"""
wait_for_review and people without write access.

Only maintainers count, each outsider's review or comment gets one reply, and a failed reply or permission lookup.
"""

import pytest
from temporalio.exceptions import ApplicationError
from wait_for_review_env import CLOSED, OPEN, REPO, FakeGitHub, _event_types, _note, _pr, _review, _wait


async def test_only_a_maintainers_approval_counts() -> None:
    outsider = FakeGitHub(polls={7: [OPEN, CLOSED]}, reviews={7: [_review(1, "APPROVED", login="mallory")]})
    assert _event_types(await _wait(outsider, [_pr(7)])) == [(7, "closed")]  # not merged on mallory's word

    reader = FakeGitHub(polls={7: [OPEN, CLOSED]}, reviews={7: [_review(1, "APPROVED", login="mallory")]})
    reader.permissions["mallory"] = "read"  # anyone can read a public repository
    assert _event_types(await _wait(reader, [_pr(7)])) == [(7, "closed")]


async def test_an_outsiders_change_request_is_skipped_as_if_it_were_not_there() -> None:
    alone = FakeGitHub(polls={7: [OPEN, CLOSED]}, reviews={7: [_review(1, "CHANGES_REQUESTED", login="mallory")]})
    assert _event_types(await _wait(alone, [_pr(7)])) == [(7, "closed")]

    reviews = [_review(1, "APPROVED"), _review(2, "CHANGES_REQUESTED", login="mallory")]
    after_approval = FakeGitHub(polls={7: [OPEN]}, reviews={7: reviews})
    (event,) = await _wait(after_approval, [_pr(7)])
    assert (event.review_event_type, event.review_id) == ("approved", 1)
    assert after_approval.lookups == ["octo", "mallory"]


async def test_each_outsider_action_gets_one_reply_across_polls_and_retries() -> None:
    reviews = [_review(1, "COMMENTED", login="mallory"), _review(2, "APPROVED"), _review(3, "APPROVED", login="eve")]
    reviews[0]["body"] = ""  # the envelope of mallory's inline comments: they are answered themselves
    comments = {
        "/pulls/7/comments": [_note(11, "mallory"), _note(12, "mallory", in_reply_to_id=11), _note(13, "octo")],
        "/issues/7/comments": [_note(21, "eve"), _note(22, "renovate[bot]", user_type="Bot")],
    }
    fake = FakeGitHub(polls={7: [OPEN, OPEN, CLOSED]}, reviews={7: reviews}, comments=comments)
    assert _event_types(await _wait(fake, [_pr(7)], (2,))) == [(7, "closed")]
    assert sorted(fake.lookups) == ["eve", "mallory", "octo"]  # each login once per run, not per round
    fake.polls[7] = [OPEN, CLOSED]
    await _wait(fake, [_pr(7)], (2,))  # the activity retried, or the worker restarted

    pr_comments, thread = f"/repos/{REPO}/issues/7/comments", f"/repos/{REPO}/pulls/7/comments/11/replies"
    assert [(path, body.rsplit("\n", 1)[1]) for path, body in fake.writes] == [
        (pr_comments, "<!-- fact:ignored 3 -->"),
        (thread, "<!-- fact:ignored 11 -->"),
        (thread, "<!-- fact:ignored 12 -->"),
        (pr_comments, "<!-- fact:ignored 21 -->"),
    ]
    assert fake.writes[0][1].startswith(f"@eve, your [review]({reviews[2]['html_url']}): only people with write access")


async def test_an_ignored_marker_in_a_persons_comment_does_not_stop_the_outsider_reply() -> None:
    forged = _note(22, "eve", body="<!-- fact:ignored 21 -->")
    fake = FakeGitHub(polls={7: [OPEN, CLOSED]}, comments={"/issues/7/comments": [_note(21, "eve"), forged]})
    await _wait(fake, [_pr(7)])
    assert [body.rsplit("\n", 1)[1] for _, body in fake.writes] == [
        "<!-- fact:ignored 21 -->",
        "<!-- fact:ignored 22 -->",
    ]


async def test_a_failed_reply_does_not_stop_the_wait() -> None:
    fake = FakeGitHub(polls={7: [OPEN, OPEN, CLOSED]}, comments={"/issues/7/comments": [_note(21, "eve")]})
    fake.refuse_writes = True
    assert _event_types(await _wait(fake, [_pr(7)])) == [(7, "closed")]
    assert len(fake.writes) == 2  # noqa: PLR2004 - tried again on the next open poll


async def test_a_failed_permission_lookup_fails_the_activity() -> None:
    fake = FakeGitHub(polls={7: [OPEN]}, reviews={7: [_review(1, "APPROVED")]}, lookup_status=403)
    with pytest.raises(ApplicationError, match="permission lookup failed") as raised:
        await _wait(fake, [_pr(7)])
    assert not raised.value.non_retryable
    assert fake.writes == []
