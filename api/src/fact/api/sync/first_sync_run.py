"""
Run the first sync of one project (`fact.api.sync.first_sync`), beside a full pass, one project at a time.

The service calls `run_next` every `task_sync.first_sync_poll_seconds`. It takes the `first_sync` lease (one first
sync at a time, across instances), picks the project asked first whose retry time came, and names its task repository
on the lease, so the full pass skips it; a full pass reading that very repository now makes it wait for the next poll.
It reads the repository with the full pass's own phases limited to it (changes, crawl, hydrate), box after box of
`box` seconds, until it was read whole, then clears the request and fills the project's pool (`start_project_pool`).

Each phase saves its place (the cursor, the crawl's page, each row's last read), so a restart, a GitHub failure or the
rate floor in the middle leaves the request and the next attempt goes on from there. A failure or the rate floor counts
as a failed attempt (`first_sync.failed`); a stop of the service does not.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from fact.api.mirror.repos import SyncedRepos, synced_repos
from fact.api.projects import ref_of
from fact.api.scheduler import start_project_pool
from fact.api.sync import first_sync
from fact.api.sync.budget import Budgets, Deadline, SyncContext
from fact.api.sync.changes import read_changes
from fact.api.sync.crawl import crawl_repo
from fact.api.sync.hydrate import hydrate_due
from fact.api.sync.lease import FULL_PASS, Lease, live_subject
from fact.api.sync.run import refresh_mirror
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.settings import Settings
from fact.core.settings_sections import TaskSyncSettings
from fact.core.task_mirror_models import TaskCursor
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)


class _RateFloorError(Exception):
    """The repository's installation is under the rate floor: the attempt fails, and waits."""


@dataclass(frozen=True)
class Attempt:
    project: str
    repo: str


async def _read(ctx: SyncContext, attempt: Attempt, settings: Settings) -> bool:
    """Read the repository box after box until it was read whole (True), or the service stops (False)."""
    task_sync = settings.task_sync
    interval = timedelta(seconds=task_sync.crawl_interval_seconds)
    max_age = timedelta(seconds=task_sync.hydrate_max_age_seconds)
    repo, project, session = attempt.repo, attempt.project, ctx.session
    while True:
        changes = await read_changes(ctx, repo, project)
        crawled = await crawl_repo(ctx, repo, project, interval, task_sync.crawl_pages_per_pass)
        await refresh_mirror(session)
        hydrated = await hydrate_due(ctx, max_age, max_age, {repo})  # closed rows too: it reads the repository whole
        await refresh_mirror(session)
        cursor = await session.get(TaskCursor, repo)
        crawl_on = task_sync.crawl_pages_per_pass > 0
        if first_sync.read_whole(repo, changes, crawled, hydrated, cursor, crawl_on=crawl_on):
            return True
        if changes.skipped or crawled.skipped or repo.lower() in {r.lower() for r in hydrated.skipped}:
            raise _RateFloorError(repo)  # under the floor, or GitHub refused the hydrate's reads
        if ctx.deadline.passed():
            return False
        log.info("task_sync_first_sync_box", project=project, repo=repo)


async def _attempt(state: State, session: AsyncSession, app: GitHubApp, lease: Lease) -> Attempt | None:
    """Pick the next project, name its repository on the lease; None when none is due or the full pass reads it."""
    project = await first_sync.next_due(session, datetime.now(UTC))
    if project is None:
        return None
    synced = await synced_repos(session, state.settings, [ref_of(project)], app)
    if project.name in synced.unreadable:
        await first_sync.failed(session, project.name, state.settings.task_sync, datetime.now(UTC), "config unread")
        return None
    if not synced.github:  # its tasks are not GitHub issues any more: nothing to read
        await first_sync.done(session, [project.name])
        return None
    repo, _ = next(iter(synced.github.values()))
    await lease.update(subject=repo.lower())
    if await live_subject(session, FULL_PASS) == repo.lower():  # the full pass reads it now: the next poll
        return None
    return Attempt(project.name, repo)


async def run_next(state: State, app: GitHubApp, lease: Lease, box: float, stopped: Callable[[], bool]) -> str | None:
    """Run the first sync due next, holding `lease`; return the project it read whole, None otherwise."""
    if not await lease.acquire():
        return None
    try:
        async with lease.held(), state.sessions() as session:
            attempt = await _attempt(state, session, app, lease)
            if attempt is None:
                return None
            await session.commit()  # no transaction stays open while GitHub answers
            log.info("task_sync_first_sync_started", project=attempt.project, repo=attempt.repo)
            return await _run(state, session, app, attempt, box, stopped)
    finally:
        await lease.release()


async def _run(  # noqa: PLR0913, PLR0917
    state: State, session: AsyncSession, app: GitHubApp, attempt: Attempt, box: float, stopped: Callable[[], bool]
) -> str | None:
    task_sync = state.settings.task_sync
    synced = SyncedRepos({attempt.repo.lower(): (attempt.repo, attempt.project)})
    whole = False
    try:
        while not whole and not stopped():
            ctx = SyncContext(session, app, synced, Budgets(task_sync.rate_floor), Deadline(box, stopped=stopped))
            whole = await _read(ctx, attempt, state.settings)
    except (_RateFloorError, GitHubError, httpx.HTTPError, DBAPIError) as exc:
        await _failed(session, attempt, task_sync, repr(exc))
        return None
    except Exception as exc:  # reported; the request waits as after any failure
        log.exception("task_sync_first_sync_error", project=attempt.project)
        await _failed(session, attempt, task_sync, repr(exc))
        return None
    if not whole:  # the service stops: the next one goes on from the cursor
        return None
    await first_sync.done(session, [attempt.project])
    await start_project_pool(state, attempt.project)
    return attempt.project


async def _failed(session: AsyncSession, attempt: Attempt, task_sync: TaskSyncSettings, why: str) -> None:
    await session.rollback()
    await first_sync.failed(session, attempt.project, task_sync, datetime.now(UTC), why)
