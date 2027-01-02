"""
What a session going on with a chat starts from: the conversation so far and, while its PR is open, the PR and its reviews.

`docs/spec/ui-chats.md`, Once the PR is open. It is the run's first context (`RunInput.opening_context`), for every chat
that opens a PR (`fact.api.chat_reviews`, `fact.api.results_chat_context`). Anyone who can comment on the PR writes in
its reviews, so they go in as untrusted data (`untrusted_block`).
"""

import httpx
from fact.api.planning_sessions import created_tasks, last_session
from fact.api.question_answers import said_in
from fact.api.task_prs import OpenPR
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunOutcome
from fact.core.github import GitHubAppConfigError, GitHubError, split_full_name
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.payload_text import untrusted_block
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

COMMENTS_MAX = 100  # review comments read per list: a PR's latest ones
REVIEWS_MAX_BYTES = 100_000  # of the reviews in the context: a run's input is a Temporal payload


async def continuation(settings: Settings, session: AsyncSession, task: MirroredTask, pr: OpenPR) -> str:
    """
    Return the first context of a new session on a chat whose PR is open: the PR, its reviews, the conversation.

    The conversation is the task's body (the person's first message, never rewritten) and its messages; the person's
    new message is the session's first prompt, after this context. It comes last: a context too long is cut at its end.
    """
    opening = (
        f"Continues this chat, whose PR is open: {pr.url} ({pr.repo}#{pr.number}). You are on its work branch:"
        " what you commit and push now updates that PR. Read its review comments below and answer them in `.fact/`."
    )
    reviews = await review_comments(settings, pr)
    return "\n".join(
        [
            opening,
            "",
            "## The PR's review comments",
            "",
            reviews,
            "",
            *await conversation(session, task.key, task.body or ""),
        ]
    )


async def conversation(session: AsyncSession, key: str, body: str = "") -> list[str]:
    """Return the conversation of task `key` so far as markdown lines, its `body` (the person's first message) first."""
    query = (
        select(TaskMessage)
        .where(func.lower(TaskMessage.task_key) == key.lower())
        .order_by(TaskMessage.at, TaskMessage.id)
    )
    said = [f"**{each.author_type}** ({each.author}): {said_in(each)}" for each in await session.scalars(query)]
    first = [f"**person**: {body}"] if body.strip() else []
    return ["## Its conversation so far", "", *(line for each in [*first, *said] for line in (each, ""))]


async def continuation_body(session: AsyncSession, row: MirroredTask) -> str:
    """
    Return the first context of a session continuing the committed, or ended, session of `row`: its conversation, the keys created.

    The keys are its last planning run's `tasks` output; the conversation is the task's, across its runs, after the
    person's first message, the task's body.
    """
    project_id = await session.scalar(select(Project.id).where(func.lower(Project.name) == (row.project or "").lower()))
    run = await last_session(session, project_id, row.key) if project_id else None
    ended = run is not None and run.outcome != RunOutcome.SUCCEEDED
    created = await created_tasks(session, run.id) if run is not None else []
    query = (
        select(TaskMessage)
        .where(TaskMessage.project_id == project_id, func.lower(TaskMessage.task_key) == row.key.lower())
        .order_by(TaskMessage.at, TaskMessage.id)
    )
    messages = (await session.scalars(query)).all() if project_id is not None else []
    committed = [
        (
            f"Continues the committed planning session {row.key} ({row.title}). Its plan was committed: propose edits "
            "to the tasks it created, or new ones."
        ),
        "",
        "## The tasks it created",
        "",
        *([f"- {key}" for key in created] or ["None."]),
    ]
    opening = [f"Continues the chat {row.key} ({row.title}), which wrote no plan."] if ended else committed
    lines = [*opening, "", "## Its conversation", ""]
    if row.body and (not messages or messages[0].body != row.body):  # a first message with files is recorded too
        lines.append(f"**person**: {row.body}")
    for message in messages:
        lines += ["", f"**{message.author_type}** ({message.author}): {said_in(message)}"]
    return "\n".join(lines)


async def review_comments(settings: Settings, pr: OpenPR) -> str:
    """Read the PR's reviews and comments from GitHub, oldest first, as untrusted data; what could not be read, said so."""
    owner, name = split_full_name(pr.repo)
    base = f"/repos/{owner}/{name}"
    params = {"per_page": COMMENTS_MAX}
    try:
        app = github_app.shared_app(settings)
        token = await app.installation_token(pr.repo)
        async with app.api_client(token.token) as client:
            reviews = (await client.get(f"{base}/pulls/{pr.number}/reviews", params=params)).json()
            inline = (await client.get(f"{base}/pulls/{pr.number}/comments", params=params)).json()
            thread = (await client.get(f"{base}/issues/{pr.number}/comments", params=params)).json()
    except (GitHubAppConfigError, GitHubError, httpx.HTTPError) as exc:
        log.warning("chat_reviews_unread", repo=pr.repo, number=pr.number, error=str(exc))
        return f"(They could not be read from GitHub: {exc}. Read the PR yourself if you can, or ask the person.)"
    found = [
        f"- review by {_login(r)} ({str(r.get('state', '')).lower()}): {_body(r) or '(no text)'}"
        for r in _items(reviews)
        if _body(r) or r.get("state") == "CHANGES_REQUESTED"
    ]
    found += [f"- {_login(c)} on {_where(c)}: {_body(c)}" for c in _items(inline)]
    found += [f"- {_login(c)}: {_body(c)}" for c in _items(thread)]
    if not found:
        return "None yet."
    return untrusted_block(f"the reviews and comments of {pr.url}", "\n".join(found), REVIEWS_MAX_BYTES)


def _items(listed: object) -> list[dict]:
    return [item for item in listed if isinstance(item, dict)] if isinstance(listed, list) else []


def _body(item: dict) -> str:
    return str(item.get("body") or "").strip()


def _where(comment: dict) -> str:
    return f"`{comment.get('path', '?')}`" + (f" line {comment['line']}" if comment.get("line") else "")


def _login(item: dict) -> str:
    user = item.get("user")
    return str(user.get("login", "someone")) if isinstance(user, dict) else "someone"
