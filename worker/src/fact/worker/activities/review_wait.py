"""
`wait_for_review`: one round of polls over a run's open PRs, saying what happened on each PR something happened on.

Each attempt is one round: it reads each PR and its reviews and returns its events (`fact.worker.reviews.review_event`:
merged, closed, then `taken_over` when the PR's head is not one of the run's own commits (`own_heads`; its author read,
`fact.worker.pr_heads`), before any review; approved on any commit, or a review requesting changes or commenting the run has not handled,
submitted since `reviews_since`; last, `approval_settled` once a CI job of `awaiting_approval` on the PR's head is
no longer waiting for its deployment approval and has finished, approved or rejected, for the workflow to read CI
again), at most one per PR. While the run holds an approval of a PR's head for that deployment (`held_approvals`),
another approval of the same head is no event. A round that finds none fails as `NOTHING_YET` (a benign error, logged at debug),
and Temporal retries it after `REVIEW_POLL` (60 s, `POLL_RETRY`) until the run's 30 days are spent: the wait between
rounds is the server's retry timer, so no activity is held for the wait and the run's history does not grow per poll. Only maintainers'
reviews count (`fact.worker.reviews.Maintainers`, looked up once per login and run in this process); each review or
comment by anyone else since `reviews_since` gets one fixed reply (`fact.worker.outsiders`) and is otherwise ignored.
A transient GitHub error reading a PR only skips it this round; a permanent one (bad credentials, PR or App not found)
fails the activity without a retry. A permission lookup that fails (other than with a 404, which means not a
maintainer) fails the activity, which Temporal retries: the author is never counted by default. The workflow records
the wait as a gate-like step: this activity reports no step. Unchanged PRs are read with their ETag across rounds
(`fact.worker.poll_cache`).
"""

from datetime import datetime
from typing import Any

import httpx
from fact.core.activity_contract import WAIT_FOR_REVIEW
from fact.core.activity_specs import NOTHING_YET
from fact.core.github import ETagCache, GitHubAccess, GitHubError
from fact.core.github.checks import list_checks
from fact.core.github.pages import pages
from fact.core.logging import bind_run, get_logger
from fact.core.review_inputs import AwaitedApproval, ReviewEvent, WaitForReviewInput
from fact.core.types import PRRef
from fact.worker.github_errors import permanent, raise_for_github
from fact.worker.outsiders import candidates, reply_once
from fact.worker.poll_cache import PollCache
from fact.worker.pr_heads import foreign, pr_head
from fact.worker.reviews import Maintainers, pr_reviews, review_event
from temporalio import activity
from temporalio.exceptions import ApplicationError, ApplicationErrorCategory

log = get_logger(__name__)

NOTHING_YET_MESSAGE = "nothing happened on the PRs yet: polling again"
NO_APP = "GitHub App not configured: set FACT_GITHUB_APP_ID and FACT_GITHUB_APP_PRIVATE_KEY_PATH"


class ReviewWaitActivities:
    """Control zone: reads PRs and their reviews with the GitHub App."""

    def __init__(self, github: GitHubAccess | None) -> None:
        self._github = github
        self._maintainers: PollCache[tuple[str, str], Maintainers] = PollCache(lambda key: Maintainers(key[1]))
        self._etags: PollCache[str, ETagCache] = PollCache(lambda _: ETagCache())  # by run

    @activity.defn(name=WAIT_FOR_REVIEW)
    async def wait_for_review(self, spec: WaitForReviewInput) -> list[ReviewEvent]:
        """Return this round's events on `spec.prs`, in their order; `NOTHING_YET` while nothing happened."""
        github = self._github
        if github is None:
            raise ApplicationError(NO_APP, non_retryable=True)
        handled = frozenset(spec.handled_reviews)
        etags = self._etags.get(spec.run_id)
        awaited = {(a.pr.repo, a.pr.number): a for a in spec.awaiting_approval}
        with bind_run(spec.run_id):
            events = []
            for pr in spec.prs:
                lookup = self._maintainers.get((spec.run_id, pr.repo))
                approval = awaited.get((pr.repo, pr.number))
                held = next(
                    (h.head_sha for h in spec.held_approvals if (h.repo, h.number) == (pr.repo, pr.number)), None
                )
                if (
                    event := await self._poll(
                        github,
                        pr,
                        handled,
                        spec.reviews_since,
                        lookup,
                        etags=etags,
                        own=spec.own_heads,
                        approval=approval,
                        held_head=held,
                    )
                ) is not None:
                    log.info(
                        "review_event",
                        pr=event.pr.url,
                        review_event_type=event.review_event_type,
                        review=event.review_id,
                    )
                    events.append(event)
        if not events:
            raise ApplicationError(NOTHING_YET_MESSAGE, type=NOTHING_YET, category=ApplicationErrorCategory.BENIGN)
        return events

    @staticmethod
    async def _poll(  # noqa: PLR0913 - the PR, what the run handled, and the call's lookups and ETags
        github: GitHubAccess,
        pr: PRRef,
        handled: frozenset[int],
        since: datetime | None,
        lookup: Maintainers,
        *,
        etags: ETagCache,
        own: list[str],
        approval: AwaitedApproval | None = None,
        held_head: str | None = None,
    ) -> ReviewEvent | None:
        """Return the PR's event, or None while nothing happened or after a transient error."""
        try:
            token = await github.installation_token(pr.repo)  # cached until near expiry
            async with github.api_client(token.token, etags) as client:
                body = (await client.get(f"/repos/{pr.repo}/pulls/{pr.number}")).json()
                if body.get("merged") or body.get("state") == "closed":
                    return review_event(pr, body, [], handled, maintainers=(), since=since)
                head = await pr_head(client, pr, body, own)
                if foreign(head, own):  # someone else pushed: before any review, the run ends on it
                    current = pr.model_copy(update={"head_sha": head.sha})
                    return ReviewEvent(pr=current, review_event_type="taken_over", head=head)
                reviews = await pr_reviews(client, pr)
                inline = await pages(client, f"/repos/{pr.repo}/pulls/{pr.number}/comments")
                conversation = await pages(client, f"/repos/{pr.repo}/issues/{pr.number}/comments")
                read = (reviews, inline, conversation)
                slug = (await github.app_info()).slug
                held = held_head == head.sha
                event = await _decide(
                    client, pr, body, read, lookup, handled=handled, since=since, slug=slug, approval_held=held
                )
                if event is None and approval is not None and await _approval_settled(client, approval):
                    return ReviewEvent(pr=pr, review_event_type="approval_settled")
                return event
        except GitHubError as exc:
            raise_for_github(exc)
            log.warning("pr_poll_failed", pr=pr.url, error=str(exc))
            return None
        except httpx.HTTPError as exc:
            log.warning("pr_poll_failed", pr=pr.url, error=f"{type(exc).__name__}: {exc}")
            return None


type Items = list[dict[str, Any]]


async def _approval_settled(client: httpx.AsyncClient, approval: AwaitedApproval) -> bool:
    """Whether a CI job that waited for its deployment approval has finished (or is gone from the head's checks)."""
    pr = approval.pr
    checks = {c.name: c for c in await list_checks(client, pr.repo, pr.head_sha)}
    return any(name not in checks or checks[name].done for name in approval.checks)


async def _decide(  # noqa: PLR0913 - the PR as read, and what the run already handled
    client: httpx.AsyncClient,
    pr: PRRef,
    body: dict[str, Any],
    read: tuple[Items, Items, Items],
    lookup: Maintainers,
    *,
    handled: frozenset[int],
    since: datetime | None,
    slug: str,
    approval_held: bool,
) -> ReviewEvent | None:
    """Reply once to each outsider's action on the open PR, then return its event from its maintainers' reviews."""
    reviews, inline, conversation = read
    actions = candidates(reviews, inline, conversation, since)
    try:
        maintainers = await lookup.among(client, [a.login for a in actions])
    except (GitHubError, httpx.HTTPError) as exc:
        msg = f"permission lookup failed, no author counted: {type(exc).__name__}: {exc}"
        raise ApplicationError(msg, non_retryable=isinstance(exc, GitHubError) and permanent(exc)) from exc
    outsiders = [a for a in actions if a.login not in maintainers]
    await reply_once(client, pr.repo, pr.number, outsiders, comments=[*inline, *conversation], slug=slug)
    return review_event(
        pr, body, reviews, handled, maintainers=maintainers, since=since, inline=inline, approval_held=approval_held
    )
