"""
Read a PR's reviews and a PR's or an issue's comments through the GitHub REST API, and pick what a review wait sees.

Only maintainers count: a review or a comment is taken only when its author is a person with `write`, `maintain` or
`admin` permission on the repository (`Maintainers`, `GET /repos/{repo}/collaborators/{login}/permission`). Bots, fact's
own replies among them, and everyone else are left out, as if they were not there. A lookup that fails other than with
a 404 raises: the author is never counted by default.

`review_event` decides from the PR and its maintainers' reviews (oldest first, as GitHub lists them): merged or closed
first; then the first `CHANGES_REQUESTED` review the run has not handled; then an `APPROVED` review, not handled yet and
newer than every `CHANGES_REQUESTED` review (a reviewer who accepts fact's push-back approves), on any commit: an
approval holds through fact's own pushes, and the workflow checks that the head is one it pushed. The latest such approval
is returned with the earlier unhandled ones it supersedes, so none of them is acted on again; last, the first `COMMENTED`
review not handled yet and newer than every `CHANGES_REQUESTED` review, with a body or inline comments (a reply-only
round). An approval also returns the unhandled `COMMENTED` reviews submitted before it (`overtaken_comments`): it
overtakes them, so none starts a round after the merge.
Reviews submitted before `since` (the run's start) are ignored: on a PR an earlier run opened, that run answered them.
"""

import re
from collections.abc import Collection, Iterable
from datetime import datetime
from typing import Any

import httpx
from fact.core.activity_contract import Comment, CommentType, ReviewEvent
from fact.core.github import GitHubNotFoundError
from fact.core.types import PRRef

PAGE_SIZE = 100
MAX_PAGES = 20  # 2,000 reviews or comments on one PR is far more than any real review
APPROVED = "APPROVED"
CHANGES_REQUESTED = "CHANGES_REQUESTED"
COMMENTED = "COMMENTED"
BOT = "Bot"
MAINTAINER_PERMISSIONS = frozenset({"admin", "write"})  # GitHub reports `maintain` as `write` here


async def paged(client: httpx.AsyncClient, path: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Every item of a GitHub list endpoint, oldest first, page by page."""
    items: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        batch = (
            await client.get(path, params={**(params or {}), "per_page": str(PAGE_SIZE), "page": str(page)})
        ).json()
        items.extend(batch)
        if len(batch) < PAGE_SIZE:
            break
    return items


def mentions(body: str, slug: str) -> bool:
    """Whether `body` mentions `@<slug>` (case-insensitive, not as part of a longer login or an email address)."""
    return re.search(rf"(?<![\w@.-])@{re.escape(slug)}(?![\w-])", body, re.IGNORECASE) is not None


def login_of(item: dict[str, Any]) -> str:
    return str((item.get("user") or {}).get("login") or "")


def by_person(item: dict[str, Any]) -> bool:
    user = item.get("user") or {}
    return bool(user) and user.get("type") != BOT


class Maintainers:
    """
    Which logins have write access to one repository, each looked up once per instance (one per run and process).

    A 404 (not a collaborator, or no such user) means not a maintainer; any other failure raises, never counting the
    author by default.
    """

    def __init__(self, repo: str) -> None:
        self._repo = repo
        self._known: dict[str, bool] = {}

    async def check(self, client: httpx.AsyncClient, login: str) -> bool:
        if login not in self._known:
            self._known[login] = await self._lookup(client, login)
        return self._known[login]

    async def among(self, client: httpx.AsyncClient, logins: Iterable[str]) -> frozenset[str]:
        """Return the maintainers among `logins`, looking up with `client` those not known yet."""
        return frozenset([login for login in dict.fromkeys(logins) if await self.check(client, login)])

    async def _lookup(self, client: httpx.AsyncClient, login: str) -> bool:
        try:
            body = (await client.get(f"/repos/{self._repo}/collaborators/{login}/permission")).json()
        except GitHubNotFoundError:
            return False
        return body.get("permission") in MAINTAINER_PERMISSIONS


def _after(review: dict[str, Any], since: datetime | None) -> bool:
    submitted = review.get("submitted_at")
    return since is None or not submitted or _time(submitted) >= since


def review_event(  # noqa: PLR0913 - the PR as read, what the run handled, who counts
    pr: PRRef,
    body: dict[str, Any],
    reviews: list[dict[str, Any]],
    handled: Collection[int],
    *,
    maintainers: Collection[str],
    since: datetime | None = None,
    inline: Iterable[dict[str, Any]] = (),
) -> ReviewEvent | None:
    """
    Return the first event on the PR (`body` is its `GET /pulls/{n}`), or None while nothing needs the run.

    Only the reviews by a person in `maintainers` count; any other is skipped as if it were not there. `inline` is the
    PR's inline comments: a `COMMENTED` review without a body counts only when some of them belong to it.
    """
    reviews = [r for r in reviews if _after(r, since) and by_person(r) and login_of(r) in maintainers]
    head = str((body.get("head") or {}).get("sha") or pr.head_sha)
    current = pr.model_copy(update={"head_sha": head})
    if body.get("merged"):
        return ReviewEvent(pr=current, review_event_type="merged")
    if body.get("state") == "closed":
        return ReviewEvent(pr=current, review_event_type="closed")
    last_changes = -1
    for i, review in enumerate(reviews):
        if review.get("state") != CHANGES_REQUESTED:
            continue
        last_changes = i
        if review["id"] not in handled:
            return ReviewEvent(
                pr=current, review_event_type="changes_requested", review_id=review["id"], reviewer=login_of(review)
            )
    unhandled = [r for r in reviews[last_changes + 1 :] if r["id"] not in handled]
    with_inline = {c.get("pull_request_review_id") for c in inline}
    commented = [
        r
        for r in unhandled
        if r.get("state") == COMMENTED and (str(r.get("body") or "").strip() or r["id"] in with_inline)
    ]
    approvals = [r for r in unhandled if r.get("state") == APPROVED]
    if approvals:
        *older, latest = approvals
        before = {r["id"] for r in unhandled[: unhandled.index(latest)]}
        return ReviewEvent(
            pr=current,
            review_event_type="approved",
            review_id=latest["id"],
            reviewer=login_of(latest),
            commit_id=str(latest.get("commit_id") or ""),
            older_approvals=[r["id"] for r in older],
            overtaken_comments=[r["id"] for r in commented if r["id"] in before],
        )
    if commented:
        first = commented[0]
        return ReviewEvent(pr=current, review_event_type="commented", review_id=first["id"], reviewer=login_of(first))
    return None


async def pr_reviews(client: httpx.AsyncClient, pr: PRRef) -> list[dict[str, Any]]:
    return await paged(client, f"/repos/{pr.repo}/pulls/{pr.number}/reviews")


def _time(value: object) -> datetime:
    return datetime.fromisoformat(str(value))


def _comment(item: dict[str, Any], comment_type: CommentType, created: str = "created_at") -> Comment:
    review_id = item.get("id") if comment_type == "review" else item.get("pull_request_review_id")
    return Comment(
        id=item["id"],
        comment_type=comment_type,
        author=login_of(item),
        body=str(item.get("body") or ""),
        created_at=_time(item[created]),
        url=str(item.get("html_url") or ""),
        path=str(item.get("path") or ""),
        line=item.get("line") or item.get("original_line"),
        review_id=review_id,
        in_reply_to=item.get("in_reply_to_id"),
    )


def _wanted(comment: Comment, since: datetime | None, review_id: int | None) -> bool:
    if review_id is not None and comment.review_id == review_id:
        return True
    return since is None or comment.created_at >= since


async def collect(  # noqa: PLR0913 - where to read, and from when
    client: httpx.AsyncClient,
    repo: str,
    number: int,
    *,
    pull_request: bool,
    since: datetime | None,
    review_id: int | None,
    mention: str | None = None,
) -> list[Comment]:
    """
    Maintainers' comments on the PR or issue since `since` (with all of review `review_id`), oldest first.

    With `mention` (the App's slug), only the comments that mention `@<mention>`.
    """
    found: list[Comment] = []
    if pull_request:
        reviews = await paged(client, f"/repos/{repo}/pulls/{number}/reviews")
        found += [_comment(r, "review", "submitted_at") for r in reviews if by_person(r) and r.get("submitted_at")]
        inline = await paged(client, f"/repos/{repo}/pulls/{number}/comments")
        found += [_comment(c, "review_comment") for c in inline if by_person(c)]
    conversation = await paged(client, f"/repos/{repo}/issues/{number}/comments")
    found += [_comment(c, "comment") for c in conversation if by_person(c)]
    wanted = [c for c in found if c.body.strip() and _wanted(c, since, review_id)]
    if mention is not None:
        wanted = [c for c in wanted if mentions(c.body, mention)]
    maintainers = await Maintainers(repo).among(client, (c.author for c in wanted))
    kept = [c for c in wanted if c.author in maintainers]
    return sorted(kept, key=lambda c: c.created_at)
