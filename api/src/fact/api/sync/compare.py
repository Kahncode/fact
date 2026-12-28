"""
The comparison: once a day per task repository, its open tasks at GitHub against the mirror's.

The changes phase cannot show a blocked-by link or a sub-issue added (GitHub does not bump `updated_at`), nor an issue
deleted, and a row the mirror lost (a restored backup, a bug) never comes back by itself. The comparison lists the
repository's open `fact:*` issues with their relations in GraphQL, the oldest first, 100 a page, and saves what
differs. A task open in the mirror that a page should have held and did not goes on the to-read list, whose reader finds
it closed, unlabeled, moved or gone: nothing is removed here. Each difference corrected is logged with its fields
(`task_sync_corrected`).

A page is saved with the comparison's place, on the repository's cursor, in one transaction, so a comparison goes on
over passes and through restarts; one that finds nothing writes that row alone. What it cost follows what is open.

A repository's first comparison is its first sync: closed tasks are not imported, and the cursor of its changes
(`task_cursors.since`) starts when the comparison did, so nothing changed meanwhile is missed.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial

from fact.api.mirror import to_read
from fact.api.mirror.conflicts import committed
from fact.api.mirror.graphql import OpenPage, read_open, task_labels
from fact.api.mirror.repos import link_repos
from fact.api.mirror.trust import judge
from fact.api.mirror_writes.save import Saved, save_issues
from fact.api.sync.budget import SyncContext
from fact.api.sync.changes import cursor_of
from fact.api.sync.github import repo_client
from fact.api.sync.read_list import log_correction
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

COMPARE_EVERY = timedelta(days=1)


@dataclass
class Compared:
    repo: str
    pages: int = 0  # pages read; 0: it was not due
    tasks: int = 0  # open tasks GitHub listed
    differed: int = 0  # of them, those the mirror lacked or had otherwise
    unlisted: int = 0  # the mirror's open tasks GitHub did not list, put on the to-read list
    skipped: bool = False  # under the rate floor
    finished: bool = True  # False: the time box cut it, or it was skipped


def due(cursor: TaskCursor, now: datetime, asked_at: datetime | None = None) -> bool:
    """Whether a comparison is going on, or the last one ended over a day ago, before `asked_at`, or never did."""
    done = cursor.compared_at
    if cursor.compare_started_at is not None or done is None:
        return True
    return now - done >= COMPARE_EVERY or (asked_at is not None and done < asked_at)


def ask(cursor: TaskCursor, now: datetime) -> None:
    """Start a comparison from its first page, whenever the last one was: the next pass goes on with it."""
    cursor.compare_started_at, cursor.compare_after, cursor.compare_created_after = now, None, None


async def compare_repo(ctx: SyncContext, repo: str, asked_at: datetime | None = None) -> Compared:
    """Compare `repo`'s open tasks if it is due (`due`), page by page, until the last one or the time box."""
    session, found, now = ctx.session, Compared(repo), utcnow()
    cursor = await cursor_of(session, repo)
    ctx.budgets.load(repo, cursor.budgets)
    if not due(cursor, now, asked_at):
        await session.commit()
        return found
    if ctx.budgets.low(repo, "graphql"):
        log.info("task_sync_rate_floor", repo=repo, budgets=ctx.budgets.of(repo))
        await session.commit()
        found.skipped, found.finished = True, False
        return found
    started = cursor.compare_started_at
    if started is None or now - started >= COMPARE_EVERY:  # one going on for a day starts again: its page is stale
        ask(cursor, now)
    if cursor.since is None:
        cursor.since = now
    first, after = cursor.compared_at is None, cursor.compare_after
    links = await link_repos(session)
    await session.commit()  # no transaction is open while GitHub answers
    await _pages(ctx, found, after, links, first=first)
    log.info("task_sync_compared", **vars(found), first=first)
    return found


async def _pages(ctx: SyncContext, found: Compared, after: str | None, links: list[str], *, first: bool) -> None:
    """Read and save the pages from `after` on, until the last one, the time box or the rate floor."""
    repo = found.repo
    async with repo_client(ctx.app, repo, ctx.budgets, links) as client:
        labels = await task_labels(client, repo)
        while True:
            asked = utcnow()
            page = await read_open(client, repo, labels, after)
            page = OpenPage([await judge(client, ctx.app, issue) for issue in page.issues], page.after)
            saved, unlisted = await committed(ctx.session, partial(_save, ctx, repo, page, asked))
            found.pages += 1
            found.tasks += len(page.issues)
            found.differed += len(saved.differs)
            found.unlisted += unlisted
            if not first:  # a first one finds everything: nothing was missed
                for key, fields in saved.differs.items():
                    log_correction(key, fields)
            if (after := page.after) is None:
                return
            if ctx.deadline.passed() or ctx.budgets.low(repo, "graphql"):
                found.finished = False
                return


async def _save(ctx: SyncContext, repo: str, page: OpenPage, asked: datetime) -> tuple[Saved, int]:
    """Save what differs on the page, list the tasks it should have held and did not, and move the comparison's place."""
    session, last = ctx.session, page.after is None
    cursor = await cursor_of(session, repo)
    saved = await save_issues(session, page.issues, ctx.synced, asked, mark_unchanged=False)
    upto = max((issue.created_at for issue in page.issues if issue.created_at), default=None)
    listed = [issue.key.lower() for issue in page.issues]
    span = _span(cursor.compare_created_after, None if last else upto)
    unlisted = await _unlisted(session, repo, listed, asked, span)
    await to_read.add(session, unlisted, by_comparison=True)
    cursor.compare_after, cursor.compare_created_after = page.after, upto or cursor.compare_created_after
    if last:
        cursor.compare_started_at, cursor.compare_created_after, cursor.compared_at = None, None, utcnow()
    cursor.budgets, cursor.updated_at = ctx.budgets.of(repo), utcnow()
    return saved, len(unlisted)


def _span(after: datetime | None, upto: datetime | None) -> list[ColumnElement[bool]]:
    """Match the tasks created in the span a page covers, both ends in it; `upto` None: the last page, to the end."""
    created = MirroredTask.created_at
    span = [] if after is None else [or_(created.is_(None), created >= after)]
    return span if upto is None else [*span, created <= upto]


async def _unlisted(
    session: AsyncSession, repo: str, listed: Iterable[str], asked: datetime, span: list[ColumnElement[bool]]
) -> list[str]:
    """Return the repository's open tasks of the mirror, not read since `asked`, that are not among `listed`."""
    query = select(MirroredTask.key).where(
        func.lower(MirroredTask.repo) == repo.lower(),
        MirroredTask.minimal.is_(False),
        MirroredTask.state == "open",
        func.lower(MirroredTask.key).not_in(list(listed)),
        or_(MirroredTask.synced_at.is_(None), MirroredTask.synced_at <= asked),
        *span,
    )
    return list(await session.scalars(query))
