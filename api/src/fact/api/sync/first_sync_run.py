"""
Read a project's tasks for its first sync (`fact.api.sync.first_sync`), in place of a pass's own GitHub phases.

It runs the same phases (changes, crawl, hydrate) over the project's task repository again and again, until it was read
whole or the pass's time box is up, then clears the request. Closed rows are read as often as the others, so the
repository is read whole.

Each phase saves its place (the cursor, the crawl's page, each row's last read), so after a restart, a GitHub failure,
the rate floor or the time box, the request stays and the project's next pass goes on from there. A failure or the rate
floor counts as a failed attempt (`first_sync.failed`), which waits; the time box and a stop of the service do not.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from fact.api.sync import first_sync
from fact.api.sync.budget import SyncContext
from fact.api.sync.changes import read_changes
from fact.api.sync.crawl import crawl_repo
from fact.api.sync.hydrate import hydrate_due
from fact.core.github import GitHubError
from fact.core.logging import get_logger
from fact.core.settings import Settings
from fact.core.task_mirror_models import TaskCursor
from sqlalchemy.exc import DBAPIError

log = get_logger(__name__)


class _FailedError(Exception):
    """The attempt fails, and waits: the config unread, or the repository's installation under the rate floor."""


@dataclass(frozen=True)
class FirstSync:
    whole: bool = False  # its request is cleared
    retry_at: datetime | None = None  # it failed, and is tried again then; None: it did not


async def read_first(ctx: SyncContext, settings: Settings) -> FirstSync:
    """Read the project's task repository until it was read whole or the time box is up."""
    log.info("task_sync_first_sync_started", project=ctx.project, repos=ctx.repos)
    try:
        for repo in _repos(ctx):
            if not await _read(ctx, repo, settings):
                return FirstSync()
    except (_FailedError, GitHubError, httpx.HTTPError, DBAPIError) as exc:
        await ctx.session.rollback()
        now = datetime.now(UTC)
        return FirstSync(retry_at=await first_sync.failed(ctx.session, ctx.project, settings.task_sync, now, repr(exc)))
    await first_sync.done(ctx.session, ctx.project)
    return FirstSync(whole=True)


def _repos(ctx: SyncContext) -> tuple[str, ...]:
    """Return what to read; nothing when its tasks are not GitHub issues any more, or another project's pass reads them."""
    if ctx.project in ctx.synced.unreadable:
        msg = "config unread"
        raise _FailedError(msg)
    return ctx.repos


async def _read(ctx: SyncContext, repo: str, settings: Settings) -> bool:
    """Read the repository, phases after phases, until it was read whole (True) or the time box is up (False)."""
    task_sync = settings.task_sync
    interval = timedelta(seconds=task_sync.crawl_interval_seconds)
    max_age = timedelta(seconds=task_sync.hydrate_max_age_seconds)
    crawl_on = task_sync.crawl_pages_per_pass > 0
    while True:
        changes = await read_changes(ctx, repo)
        crawled = await crawl_repo(ctx, repo, interval, task_sync.crawl_pages_per_pass)
        hydrated = await hydrate_due(ctx, max_age, max_age)
        cursor = await ctx.session.get(TaskCursor, repo)
        if first_sync.read_whole(repo, changes, crawled, hydrated, cursor, crawl_on=crawl_on):
            return True
        if changes.skipped or crawled.skipped or repo.lower() in {r.lower() for r in hydrated.skipped}:
            msg = f"{repo}: under the rate floor, or GitHub refused the hydrate's reads"
            raise _FailedError(msg)
        if ctx.deadline.passed():
            return False
