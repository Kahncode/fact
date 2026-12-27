"""The `wait_for_review` tests' world: a scripted GitHub API, and rounds run as Temporal's retries run them."""

import json
from dataclasses import dataclass, field
from datetime import datetime

import httpx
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
    held: tuple[PRRef, ...] = (),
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
        held_approvals=list(held),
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
