"""
Read a project's tasks for its first sync (`fact.api.sync.first_sync`), in place of a pass's own GitHub phases.

It is a comparison of the project's task repository's open tasks (`fact.api.sync.compare`), then a read of what changed
since that comparison started and of what is on the to-read list; it then clears the request. Closed tasks are not
imported. A comparison that ended after the request counts, so the repository is not listed twice.

The comparison and the changes save their place, so after a restart, a GitHub failure, the rate floor or the time box,
the request stays and the project's next pass goes on from there. A failure or the rate floor counts as a failed attempt
(`first_sync.failed`), which waits; the time box and a stop of the service do not.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
from fact.api.mirror import to_read
from fact.api.sync import first_sync
from fact.api.sync.budget import SyncContext
from fact.api.sync.changes import read_changes
from fact.api.sync.compare import compare_repo
from fact.api.sync.read_list import ListRead, ListReader, read_repo
from fact.core.github import GitHubError
from fact.core.logging import get_logger
from sqlalchemy.exc import DBAPIError

log = get_logger(__name__)


class _FailedError(Exception):
    """The attempt failed, for a reason that is no exception of its own: the rate floor, a config that cannot be read."""


@dataclass(frozen=True)
class FirstSync:
    whole: bool = False  # its request is cleared
    retry_at: datetime | None = None  # it failed, and is tried again then; None: it did not
    listed: ListRead = field(default_factory=ListRead)  # what it read of the to-read list


async def read_first(ctx: SyncContext, reader: ListReader, asked_at: datetime) -> FirstSync:
    """Read the project's task repository, its first sync asked for at `asked_at`, whole or until the time box is up."""
    log.info("task_sync_first_sync_started", project=ctx.project, repos=ctx.repos)
    listed, task_sync = ListRead(), reader.settings.task_sync
    try:
        for repo in _repos(ctx):
            if not await _read(ctx, reader, repo, asked_at, listed):
                log.info("task_sync_first_sync_box", project=ctx.project, repo=repo)
                return FirstSync(listed=listed)
    except (_FailedError, GitHubError, httpx.HTTPError, DBAPIError) as exc:
        await ctx.session.rollback()
        retry_at = await first_sync.failed(ctx.session, ctx.project, task_sync, datetime.now(UTC), repr(exc))
        return FirstSync(retry_at=retry_at, listed=listed)
    await first_sync.done(ctx.session, ctx.project)
    return FirstSync(whole=True, listed=listed)


def _repos(ctx: SyncContext) -> tuple[str, ...]:
    """Return what to read; nothing when its tasks are not GitHub issues any more, or another project's pass reads them."""
    if ctx.project in ctx.synced.unreadable:
        msg = "config unread"
        raise _FailedError(msg)
    return ctx.repos


async def _read(ctx: SyncContext, reader: ListReader, repo: str, asked_at: datetime, listed: ListRead) -> bool:
    """Compare the repository's open tasks, then read what changed meanwhile; False when the time box is up first."""
    while True:
        compared = await compare_repo(ctx, repo, asked_at)
        changes = await read_changes(ctx, repo) if compared.finished else None
        if compared.skipped or (changes is not None and changes.skipped):
            msg = f"{repo}: under the rate floor"
            raise _FailedError(msg)
        if changes is not None and changes.finished:
            break
        if ctx.deadline.passed():
            return False
    listed.add(await read_repo(reader, repo))
    if listed.failed:  # what it could not read stays on the list
        msg = f"{repo}: issues left on the to-read list"
        raise _FailedError(msg)
    left = ctx.deadline.passed() and await to_read.is_due(ctx.session, repo, datetime.now(UTC))
    await ctx.session.commit()
    return not left
