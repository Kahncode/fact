"""
The crawl phase: list a task repository whole, now and then, and read what the mirror lacks.

The changes phase sees only what changed since its cursor and the hydrate phase only re-reads rows the mirror has, so
a task the mirror lost (a restored backup, a bug, a repository registered again) would stay lost until someone edited
its issue. A lap lists the repository from its first issue (`state=all`, oldest created first, 100 a page: new issues
append, so a page number stays valid between passes) and reads, in one GraphQL batch with their relations, each issue
carrying a `fact:*` label that has no full row. It only adds and updates: nothing here deletes a row.

A lap starts when the last one finished more than `task_sync.crawl_interval_seconds` ago (a repository never crawled
starts at once) and goes on over passes, at most `task_sync.crawl_pages_per_pass` pages each, its next page kept on
the repository's cursor (`task_cursors.crawl_page`). A row a lap had to add beyond a repository's first lap is the
mirror's drift, logged as `task_sync_crawl_drift` at error level.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fact.api.mirror.graphql import Wanted, read_batch
from fact.api.mirror.issue import Issue, from_rest
from fact.api.mirror.save import save_issues
from fact.api.mirror.store import aware, mirrored
from fact.api.mirror.trust import judge
from fact.api.sync.budget import SyncContext
from fact.api.sync.changes import PER_PAGE, cursor_of
from fact.api.sync.github import repo_client
from fact.core.github.app_models import split_full_name
from fact.core.logging import get_logger
from fact.core.task_mirror_models import TaskCursor
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass
class Crawled:
    repo: str
    pages: int = 0  # pages listed
    added: int = 0  # rows the mirror lacked, read and written
    started: bool = False  # a lap began this pass
    finished: bool = False  # a lap ended this pass
    skipped: bool = False  # under the rate floor


def _url(repo: str, page: int) -> str:
    owner, name = split_full_name(repo)
    return f"/repos/{owner}/{name}/issues?state=all&sort=created&direction=asc&per_page={PER_PAGE}&page={page}"


def due(cursor: TaskCursor, interval: timedelta, now: datetime) -> bool:
    """Whether a lap is going on or the last one finished more than `interval` ago (or none ever did)."""
    done = aware(cursor.crawl_done_at)
    return cursor.crawl_page is not None or done is None or now - done >= interval


async def _lacking(session: AsyncSession, items: list[dict], repo: str) -> list[Issue]:
    """Return the page's issues carrying a `fact:*` label that have no full row."""
    read = [from_rest(item, repo) for item in items]
    labelled = [issue for issue in read if not issue.is_pr and issue.fact_labelled]
    known = await mirrored(session, [issue.key for issue in labelled])
    return [issue for issue in labelled if known.get(issue.key.lower(), True)]


async def crawl_repo(ctx: SyncContext, repo: str, interval: timedelta, pages: int) -> Crawled:
    """Read up to `pages` pages of `repo`'s lap, starting one when due; commit after each page."""
    session, found = ctx.session, Crawled(repo)
    if pages == 0:  # the crawl is off
        return found
    cursor = await cursor_of(session, repo)
    ctx.budgets.load(repo, cursor.budgets)
    if not due(cursor, interval, datetime.now(UTC)):
        return found
    if ctx.budgets.low(repo, "core") or ctx.budgets.low(repo, "graphql"):
        log.info("task_sync_rate_floor", repo=repo, budgets=ctx.budgets.of(repo))
        found.skipped = True
        return found
    first_lap = cursor.crawl_done_at is None
    if cursor.crawl_page is None:
        cursor.crawl_page, found.started = 1, True
    async with repo_client(ctx.app, repo, ctx.budgets) as client:
        while found.pages < pages and not ctx.deadline.passed():
            now = datetime.now(UTC)
            response = await client.get(_url(repo, cursor.crawl_page))
            items = response.json()
            found.pages += 1
            lacking = await _lacking(session, items, repo)
            read = await read_batch(client, [Wanted(i.key, i.node_id) for i in lacking]) if lacking else {}
            judged = [await judge(client, ctx.app, issue) for issue in filter(None, read.values())]
            if judged:  # every GitHub read of the page is done: no lock is held while one waits
                await save_issues(session, judged, ctx.synced, now)
                found.added += len(judged)
            if len(items) < PER_PAGE or "next" not in response.links:
                cursor.crawl_page, cursor.crawl_done_at, found.finished = None, now, True
            else:
                cursor.crawl_page += 1
            cursor.budgets = ctx.budgets.of(repo)
            await session.commit()
            if found.finished:
                break
    if found.added:
        log.log(
            20 if first_lap else 40,  # info: the first lap finds everything; error: later, the mirror had lost it
            "task_sync_crawl_added" if first_lap else "task_sync_crawl_drift",
            repo=repo,
            added=found.added,
        )
    return found
