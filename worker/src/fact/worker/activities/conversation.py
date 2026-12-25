"""
The GitHub side of a conversation (`fact.sdk.converse`) and of a review round, all through the GitHub App (`fact[bot]`).

- `collect_comments`: maintainers' comments on a PR or an issue since a point, with their ids: review bodies, inline
  review comments and conversation comments (an issue has only the last). Anyone else's are left out
  (`fact.worker.reviews.Maintainers`); a permission lookup that fails other than with a 404 fails the attempt. With
  `mentioning_app`, only those that mention the App (`@<slug>`, case-insensitive).
- `post_replies`: post a session's replies. A reply to an inline review comment goes in its thread; any other is a
  comment on the PR or issue that quotes what it answers. Each carries a hidden key, and a reply whose key is already
  in a comment of the App's bot user is skipped (a key in anyone else's comment does not count), so a retried attempt never posts twice. A reply to a comment the session never read is dropped.
  Threads are never resolved: that is the reviewer's call. A secret the GitHub client scrubbed from a reply is a warning
  on the session step's outputs and one `secret_scrubbed` notification (`fact.worker.scrubbed_posts`), sent once the
  attempt ends, also when a later reply failed: what was posted stays posted.
- `post_comment`: post one comment on a PR or an issue, once: a comment carrying its hidden key is not posted again
  when the App's bot user wrote the comment that carries it. It posts for no step: a secret scrubbed from it sends one
  `secret_scrubbed`, keyed `<run id>:secret_scrubbed:post_comment:<key>`.
- `request_review`: request a review on a PR, one request per login, so one GitHub refuses (such as a user without
  access) is logged and keeps no other from being asked. The run's first request on a PR (`task_key`) asks the task's
  assignees, read from its source then, else the project's `reviewers`, else the repository's owner when that is a user
  account; it asks nobody on a PR already merged. A later one asks the given reviewers alone.
- `app_slug`: the App's slug, which people mention to answer fact on an issue.

A transient GitHub error is retried by Temporal; bad credentials or a missing PR or App fail without a retry.
"""

from collections.abc import Awaitable, Callable

import httpx
from fact.core.activity_contract import APP_SLUG, COLLECT_COMMENTS, POST_COMMENT, POST_REPLIES, REQUEST_REVIEW
from fact.core.github import GitHubAccess, GitHubError, ScrubbedField, app_bodies, scrubbed_posts
from fact.core.github.pages import pages
from fact.core.logging import bind_run, get_logger
from fact.core.review_inputs import (
    AppSlugInput,
    CollectCommentsInput,
    Comment,
    PostCommentInput,
    PostRepliesInput,
    Reply,
    RequestReviewInput,
)
from fact.core.tasks import GitHubIssuesSource, is_issue, parse_key
from fact.core.types import PRRef
from fact.worker.reviews import collect
from fact.worker.scrubbed_posts import notify_scrubbed, report_scrubbed
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

PERMANENT_STATUSES = frozenset({401, 404})  # bad credentials, PR or App not found
REFUSED = 422
NO_APP = "GitHub App not configured: set FACT_GITHUB_APP_ID and FACT_GITHUB_APP_PRIVATE_KEY_PATH"
QUOTE_CHARS = 300


def comment_marker(key: str) -> str:
    return f"<!-- fact:comment {key} -->"


def reply_marker(key: str, comment_id: int) -> str:
    return f"<!-- fact:reply {key}:{comment_id} -->"


def _quote(comment: Comment) -> str:
    text = comment.body.strip()
    text = text if len(text) <= QUOTE_CHARS else text[:QUOTE_CHARS] + "…"
    quoted = "\n".join(f"> {line}" for line in text.splitlines())
    where = f"[@{comment.author}]({comment.url})" if comment.url else f"@{comment.author}"
    return f"{where} wrote:\n{quoted}"


class ConversationActivities:
    """Control zone: reads and writes comments with the GitHub App."""

    def __init__(
        self, github: GitHubAccess | None, api_url: str | None = None, http: httpx.AsyncClient | None = None
    ) -> None:
        self._github = github
        self._api_url, self._http = api_url, http  # the API, where a scrubbed reply's warning and notification go

    def _app(self) -> GitHubAccess:
        if self._github is None:
            raise ApplicationError(NO_APP, non_retryable=True)
        return self._github

    async def _with_client[T](self, repo: str, work: Callable[[httpx.AsyncClient], Awaitable[T]]) -> T:
        if self._github is None:
            raise ApplicationError(NO_APP, non_retryable=True)
        try:
            token = await self._github.installation_token(repo)
            async with self._github.api_client(token.token) as client:
                return await work(client)
        except GitHubError as exc:
            raise ApplicationError(str(exc), non_retryable=exc.status_code in PERMANENT_STATUSES) from exc
        except httpx.HTTPError as exc:
            msg = f"GitHub request failed: {type(exc).__name__}: {exc}"
            raise ApplicationError(msg) from exc

    @activity.defn(name=COLLECT_COMMENTS)
    async def collect_comments(self, spec: CollectCommentsInput) -> list[Comment]:
        with bind_run(spec.run_id):

            async def work(client: httpx.AsyncClient) -> list[Comment]:
                mention = (await self._app().app_info()).slug if spec.mentioning_app else None
                return await collect(
                    client,
                    spec.repo,
                    spec.number,
                    pull_request=spec.pull_request,
                    since=spec.since,
                    review_id=spec.review_id,
                    mention=mention,
                )

            comments = await self._with_client(spec.repo, work)
            log.info("comments_collected", repo=spec.repo, number=spec.number, comments=len(comments))
            return comments

    @activity.defn(name=APP_SLUG)
    async def app_slug(self, spec: AppSlugInput) -> str:
        with bind_run(spec.run_id):
            github = self._app()
            try:
                return (await github.app_info()).slug
            except GitHubError as exc:
                raise ApplicationError(str(exc), non_retryable=exc.status_code in PERMANENT_STATUSES) from exc
            except httpx.HTTPError as exc:
                msg = f"GitHub request failed: {type(exc).__name__}: {exc}"
                raise ApplicationError(msg) from exc

    @activity.defn(name=POST_REPLIES)
    async def post_replies(self, spec: PostRepliesInput) -> int:
        """Post each reply once; return how many were posted by this attempt."""
        with bind_run(spec.run_id):

            async def work(client: httpx.AsyncClient) -> int:
                return await _post_all(client, spec, (await self._app().app_info()).slug)

            with scrubbed_posts() as scrubbed:
                try:
                    return await self._with_client(spec.repo, work)
                finally:
                    await self._report_scrubbed(spec, scrubbed)

    async def _report_scrubbed(self, spec: PostRepliesInput, scrubbed: list[ScrubbedField]) -> None:
        """Warn on the session step and notify the project of what was scrubbed from the replies; best effort."""
        if not scrubbed:
            return
        if self._http is None or self._api_url is None or spec.step_id is None:
            log.warning("secret_scrubbed_not_reported", reason="no API or no session step", key=spec.key)
            return
        await report_scrubbed(
            self._http,
            self._api_url,
            run_id=spec.run_id,
            step_id=spec.step_id,
            step_outputs=spec.step_outputs,
            fields=scrubbed,
        )

    @activity.defn(name=POST_COMMENT)
    async def post_comment(self, spec: PostCommentInput) -> bool:
        """Post the comment unless one with its key is there already; return whether this attempt posted it."""
        marker = comment_marker(spec.key)
        path = f"/repos/{spec.repo}/issues/{spec.number}/comments"

        async def work(client: httpx.AsyncClient) -> bool:
            slug = (await self._app().app_info()).slug
            if marker in app_bodies(await pages(client, path), slug):
                return False
            await client.post(path, json={"body": f"{spec.body}\n\n{marker}"})
            return True

        with bind_run(spec.run_id):
            async with notify_scrubbed(self._http, self._api_url, spec.run_id, f"post_comment:{spec.key}"):
                posted = await self._with_client(spec.repo, work)
            log.info("comment_posted", repo=spec.repo, number=spec.number, key=spec.key, posted=posted)
            return posted

    @activity.defn(name=REQUEST_REVIEW)
    async def request_review(self, spec: RequestReviewInput) -> None:
        with bind_run(spec.run_id):
            reviewers = [r for r in spec.reviewers if r]
            assignees = await self._assignees(spec.task_key) if spec.task_key else []
            if not spec.task_key and not reviewers:
                return

            async def work(client: httpx.AsyncClient) -> None:
                logins = assignees or reviewers
                if spec.task_key:
                    if (await client.get(f"/repos/{spec.pr.repo}/pulls/{spec.pr.number}")).json().get("merged"):
                        return  # merged since: nothing left to review
                    logins = logins or await _user_owner(client, spec.pr.repo)
                await _request_each(client, spec.pr, logins)

            await self._with_client(spec.pr.repo, work)

    async def _assignees(self, task_key: str) -> list[str]:
        """Return the logins the task is assigned to now; none for an internal task or a source that cannot be read."""
        if not is_issue(task_key) or self._github is None:
            return []
        try:
            repo = parse_key(task_key).repo or ""
            return await GitHubIssuesSource(repo, self._github).assignees(task_key)
        except Exception as exc:  # noqa: BLE001 - whatever fails, the review is still requested from someone else
            log.warning("task_assignees_unreadable", task_key=task_key, error=str(exc))
            return []


async def _user_owner(client: httpx.AsyncClient, repo: str) -> list[str]:
    """Return the repository's owner when it is a user account: an organization cannot review."""
    owner = (await client.get(f"/repos/{repo}")).json()["owner"]
    return [owner["login"]] if owner["type"] == "User" else []


async def _request_each(client: httpx.AsyncClient, pr: PRRef, logins: list[str]) -> None:
    """
    Request a review from each login on its own: GitHub refuses a whole request over one login.

    A refusal (422) is logged. Any other failure is raised once every login was tried, so the attempt is retried.
    """
    path = f"/repos/{pr.repo}/pulls/{pr.number}/requested_reviewers"
    failed: Exception | None = None
    for login in logins:
        try:
            await client.post(path, json={"reviewers": [login]})
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("review_request_refused", pr=pr.url, reviewer=login, error=str(exc))
            if not (isinstance(exc, GitHubError) and exc.status_code == REFUSED):
                failed = failed or exc
        else:
            log.info("review_requested", pr=pr.url, reviewer=login)
    if failed is not None:
        raise failed


async def _posted_markers(client: httpx.AsyncClient, spec: PostRepliesInput, slug: str) -> str:
    """Every body the App's bot user posted already on the PR or issue, joined, to look for reply markers in."""
    items = await pages(client, f"/repos/{spec.repo}/issues/{spec.number}/comments")
    if any(c.comment_type == "review_comment" for c in spec.comments):
        items += await pages(client, f"/repos/{spec.repo}/pulls/{spec.number}/comments")
    return app_bodies(items, slug)


async def _post_all(client: httpx.AsyncClient, spec: PostRepliesInput, slug: str) -> int:
    by_id = {c.id: c for c in spec.comments}
    posted_before = await _posted_markers(client, spec, slug)
    posted = 0
    for reply in spec.replies:
        comment = by_id.get(reply.comment_id)
        marker = reply_marker(spec.key, reply.comment_id)
        if comment is None or not reply.body.strip():
            log.warning("reply_dropped", comment=reply.comment_id, reason="not a comment the session read, or empty")
            continue
        if marker in posted_before:
            continue
        await _post(client, spec, comment, reply, marker)
        posted += 1
    log.info("replies_posted", repo=spec.repo, number=spec.number, posted=posted, replies=len(spec.replies))
    return posted


async def _post(client: httpx.AsyncClient, spec: PostRepliesInput, comment: Comment, reply: Reply, marker: str) -> None:
    if comment.comment_type == "review_comment":
        thread = comment.in_reply_to or comment.id  # GitHub takes replies on a thread's first comment only
        path = f"/repos/{spec.repo}/pulls/{spec.number}/comments/{thread}/replies"
        await client.post(path, json={"body": f"{reply.body}\n\n{marker}"})
        return
    body = f"{_quote(comment)}\n\n{reply.body}\n\n{marker}"
    await client.post(f"/repos/{spec.repo}/issues/{spec.number}/comments", json={"body": body})
