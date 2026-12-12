"""
Refresh one issue in the mirror and say whether `start_next` should look again.

Shared by `POST /tasks/{key}/hydrate` (the worker's write-through) and the GitHub webhook (`fact.api.webhooks`): each
hydrates the issue, commits, and fills the issue's project's pool when what the scheduler reads of it changed (its
state, labels, what it waits on, its priority, its trust).
"""

from dataclasses import dataclass

from fact.api.mirror import store
from fact.api.mirror.compute import refresh
from fact.api.mirror.hydrate import hydrate
from fact.api.mirror.repos import SyncedRepos
from fact.core.github.app import GitHubApp
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

HYDRATE_ATTEMPTS = 2  # a second read when the sync inserted the same new row at the same moment


@dataclass(frozen=True)
class Refreshed:
    row: MirroredTask | None  # None: GitHub has no such task (it left the mirror), or no task needs it
    changed: str | None  # the project whose pool to fill: what `start_next` reads of the task changed; else None


def seen(row: MirroredTask | None) -> tuple[object, ...] | None:
    """Return what `start_next` reads of a row: a change to it may start work."""
    if row is None:
        return None
    labels = sorted(row.labels or [])
    return row.project, row.state, labels, list(row.waiting_on or []), row.effective_priority, row.trust


async def rehydrate(session: AsyncSession, app: GitHubApp, synced: SyncedRepos, key: str) -> Refreshed:
    """Hydrate issue `key` and commit; a GitHub error (`GitHubError`, `httpx.HTTPError`) is raised as it is."""
    before = await store.find(session, key)
    was, project = seen(before), before.project if before else None
    row = None
    for attempt in range(HYDRATE_ATTEMPTS):
        try:
            row = await hydrate(session, app, synced, key)
            await session.commit()
            break
        except IntegrityError:  # the sync made the same new row meanwhile: read it again over that row
            await session.rollback()
            if attempt == HYDRATE_ATTEMPTS - 1:
                raise
    after = await store.find(session, key)
    project = project or (after.project if after else None)
    return Refreshed(row, project if project is not None and seen(after) != was else None)


async def forget(session: AsyncSession, key: str) -> str | None:
    """Take issue `key` out of the mirror (transferred away: kept, closed, with runs) and commit; return its project, None if not mirrored."""
    row = await store.find(session, key)
    if row is None:
        return None
    project = row.project
    await store.remove(session, row, "transferred")
    await refresh(session)
    await session.commit()
    return project
