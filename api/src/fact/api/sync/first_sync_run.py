"""
Run the first sync of one project (`fact.api.sync.first_sync`), beside a full pass, one project at a time.

The service calls `run_next` every `task_sync.first_sync_poll_seconds`. It takes the `first_sync` lease (one first
sync at a time, across instances), picks the project asked first whose retry time came, and names its task repository
on the lease, so the full pass skips it; a full pass reading that very repository now makes it wait for the next poll.
It is a comparison of the repository's open tasks (`fact.api.sync.compare`), box after box of `box` seconds, then a read of
what changed since that comparison started and of what is on the to-read list; it then clears the request and fills the
project's pool (`start_ready`). Closed tasks are not imported.

The comparison and the changes save their place, so a restart, a GitHub failure or the rate floor in the middle leaves
the request and the next attempt goes on from there. A failure or the rate floor counts as a failed attempt
(`first_sync.failed`); a stop of the service does not.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from fact.api.mirror.repos import SyncedRepos, synced_repos
from fact.api.projects import ref_of
from fact.api.scheduler import start_ready
from fact.api.sync import first_sync
from fact.api.sync.budget import Budgets, Deadline, SyncContext
from fact.api.sync.changes import read_changes
from fact.api.sync.compare import compare_repo
from fact.api.sync.lease import FULL_PASS, Lease, live_subject
from fact.api.sync.read_list import ListRead, ListReader, read_repo
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.settings_sections import TaskSyncSettings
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
    asked_at: datetime


async def _read(ctx: SyncContext, attempt: Attempt) -> bool:
    """Compare the repository's open tasks, then list what changed meanwhile, in one box; whether both were done."""
    compared = await compare_repo(ctx, attempt.repo, attempt.asked_at)
    changes = await read_changes(ctx, attempt.repo) if compared.finished else None
    if compared.skipped or (changes is not None and changes.skipped):
        raise _RateFloorError(attempt.repo)
    if changes is not None and changes.finished:
        return True
    log.info("task_sync_first_sync_box", project=attempt.project, repo=attempt.repo)
    return False


async def _attempt(state: State, session: AsyncSession, app: GitHubApp, lease: Lease) -> Attempt | None:
    """Pick the next project, name its repository on the lease; None when none is due or the full pass reads it."""
    project = await first_sync.next_due(session, datetime.now(UTC))
    if project is None or project.first_sync_requested_at is None:
        return None
    asked_at = project.first_sync_requested_at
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
    return Attempt(project.name, repo, asked_at)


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
    reader = ListReader(state.settings, state.sessions, app, task_sync.rate_floor, stopped)
    whole, listed = False, ListRead()
    try:
        while not whole and not stopped():
            ctx = SyncContext(session, app, synced, Budgets(task_sync.rate_floor), Deadline(box, stopped=stopped))
            whole = await _read(ctx, attempt)
        if whole:
            listed = await read_repo(reader, attempt.repo)
    except (_RateFloorError, GitHubError, httpx.HTTPError, DBAPIError) as exc:
        await _failed(session, attempt, task_sync, repr(exc))
        return None
    except Exception as exc:  # reported; the request waits as after any failure
        log.exception("task_sync_first_sync_error", project=attempt.project)
        await _failed(session, attempt, task_sync, repr(exc))
        return None
    if listed.failed:  # what it could not read stays on the list
        await _failed(session, attempt, task_sync, "issues left on the to-read list")
        return None
    if not whole:  # the service stops: the next one goes on from the cursor
        return None
    await first_sync.done(session, [attempt.project])
    for project in sorted(listed.woken | {attempt.project}):
        await start_ready(state, project)
    return attempt.project


async def _failed(session: AsyncSession, attempt: Attempt, task_sync: TaskSyncSettings, why: str) -> None:
    await session.rollback()
    await first_sync.failed(session, attempt.project, task_sync, datetime.now(UTC), why)
