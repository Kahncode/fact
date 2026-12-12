"""
wait_for_review against a mocked GitHub API.

Merges and closes, approvals on any commit, unhandled change requests, only maintainers counting, and one reply to
each outsider's review or comment.
"""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
import pytest
from fact.core.activity_specs import NOTHING_YET
from fact.core.review_inputs import AwaitedApproval, ReviewEvent, WaitForReviewInput
from fact.core.types import PRRef
from fact.worker.activities.review_wait import ReviewWaitActivities
from fact.worker.run_scope import acting
from run_scoped_github import RUN, FakeApi, run_scoped
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

REPO = "acme/widget"
TOKEN = "ghs_pr_secret_42"  # noqa: S105 - fake
HEAD = "head2"
OPEN = {"state": "open", "merged": False, "head": {"sha": HEAD}}
MERGED = {"state": "closed", "merged": True, "head": {"sha": HEAD}}
CLOSED = {"state": "closed", "merged": False, "head": {"sha": HEAD}}
MAINTAINERS = {"octo": "write", "carol": "admin"}
MAX_ROUNDS = 10


def _review(
    review_id: int, state: str, commit: str = HEAD, login: str = "octo", at: str = "2026-11-02T10:00:00Z"
) -> dict:
    user = {"login": login, "type": "User"}
    url = f"https://github.com/{REPO}/pull/7#pullrequestreview-{review_id}"
    return {"id": review_id, "state": state, "commit_id": commit, "user": user, "submitted_at": at, "html_url": url}


def _note(note_id: int, login: str, user_type: str = "User", **extra: object) -> dict:
    url = f"https://github.com/{REPO}/pull/7#note-{note_id}"
    user = {"login": login, "type": user_type}
    return {
        "id": note_id,
        "user": user,
        "body": "do it",
        "created_at": "2026-11-02T10:00:00Z",
        "html_url": url,
        **extra,
    }


def _pr(number: int) -> PRRef:
    return PRRef(repo=REPO, number=number, url=f"https://github.com/{REPO}/pull/{number}", head_sha="head1")


@dataclass
class FakeGitHub:
    """
    Answers each PR's polls with its next scripted body (the last one repeats); `None` answers 502.

    `permissions` answers the permission lookups (a login missing is not a collaborator: 404), `lookup_status` fails
    them all; every post is recorded and, unless `refuse_writes`, added to the comments it posts to.
    """

    polls: dict[int, list[dict | None]]
    reviews: dict[int, list[dict]] = field(default_factory=dict)
    comments: dict[str, list[dict]] = field(default_factory=dict)  # by path: /pulls/7/comments, /issues/7/comments
    permissions: dict[str, str] = field(default_factory=lambda: dict(MAINTAINERS))
    lookup_status: int | None = None
    refuse_writes: bool = False
    seen: list[int] = field(default_factory=list)
    lookups: list[str] = field(default_factory=list)
    writes: list[tuple[str, str]] = field(default_factory=list)
    check_runs: list[list[dict]] = field(default_factory=list)  # each read's check runs on the head (the last repeats)

    async def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - one answer per endpoint
        path = request.url.path
        if path == "/app":
            return httpx.Response(200, json={"id": 1, "slug": "fact", "name": "fact"})
        if path.endswith("/permission"):
            return self._permission(path.split("/")[-2])
        if request.method == "POST":
            return self._post(path, json.loads(request.content)["body"])
        if path.endswith("/reviews"):
            return httpx.Response(200, json=self.reviews.get(int(path.split("/")[-2]), []))
        if path.endswith("/comments"):
            return httpx.Response(200, json=self.comments.get(path.removeprefix(f"/repos/{REPO}"), []))
        if path.endswith("/check-runs"):
            runs = self.check_runs.pop(0) if len(self.check_runs) > 1 else self.check_runs[0]
            return httpx.Response(200, json={"total_count": len(runs), "check_runs": runs})
        if path.endswith("/status"):
            return httpx.Response(200, json={"state": "success", "statuses": []})
        if path.startswith(f"/repos/{REPO}/commits/"):
            return httpx.Response(200, json={"author": None, "commit": {"author": {"name": "Pat Maintainer"}}})
        number = int(path.rsplit("/", 1)[-1])
        self.seen.append(number)
        bodies = self.polls[number]
        body = bodies.pop(0) if len(bodies) > 1 else bodies[0]
        if body is None:
            return httpx.Response(502, json={"message": "Bad Gateway"})
        return httpx.Response(200, json={"number": number, **body})

    def _permission(self, login: str) -> httpx.Response:
        self.lookups.append(login)
        if self.lookup_status:
            return httpx.Response(self.lookup_status, json={"message": "API rate limit exceeded"})
        if login not in self.permissions:
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(200, json={"permission": self.permissions[login]})

    def _post(self, path: str, body: str) -> httpx.Response:
        self.writes.append((path, body))
        if self.refuse_writes:
            return httpx.Response(403, json={"message": "nope"})
        listed = "/pulls/7/comments" if path.endswith("/replies") else path.removeprefix(f"/repos/{REPO}")
        bot = {"login": "fact[bot]", "type": "Bot"}
        self.comments.setdefault(listed, []).append({"id": 900, "user": bot, "body": body})
        return httpx.Response(201, json={"id": 900})


async def _wait(  # noqa: PLR0913 - the PRs, and what the run handled, owns and awaits
    fake: FakeGitHub,
    prs: list[PRRef],
    handled: tuple[int, ...] = (),
    since: datetime | None = None,
    *,
    own: tuple[str, ...] = (),
    awaiting: tuple[AwaitedApproval, ...] = (),
) -> list[ReviewEvent]:
    """Run rounds as Temporal's retries do, one activity attempt each, until one finds an event."""
    activities = ReviewWaitActivities(run_scoped(FakeApi(TOKEN), httpx.MockTransport(fake.handle)))
    spec = WaitForReviewInput(
        run_id="r",
        prs=prs,
        handled_reviews=list(handled),
        reviews_since=since,
        own_heads=list(own),
        awaiting_approval=list(awaiting),
    )
    for _ in range(MAX_ROUNDS):
        try:
            with acting(RUN):
                return await ActivityEnvironment().run(activities.wait_for_review, spec)
        except ApplicationError as exc:
            if exc.type != NOTHING_YET or exc.non_retryable:  # Temporal polls again after `REVIEW_POLL`
                raise
    raise AssertionError(MAX_ROUNDS)


def _event_types(events: list[ReviewEvent]) -> list[tuple[int, str]]:
    return [(e.pr.number, e.review_event_type) for e in events]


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
