"""
Refresh one issue in the mirror and say whether `start_next` should look again.

`rehydrate` is `POST /tasks/{key}/hydrate`'s (the worker's write-through) and a person's: it hydrates the issue and
commits, and the caller fills its project's pool when what the scheduler reads of it changed (its state, labels, what
it waits on, its priority, its trust). `forget` is the GitHub webhook's, for an issue transferred away.
"""

from dataclasses import dataclass

from fact.api.mirror import store
from fact.api.mirror.compute import seen
from fact.api.mirror.conflicts import committed
from fact.api.mirror.derived import refresh
from fact.api.mirror.links import load_links, references
from fact.api.mirror.repos import SyncedRepos
from fact.api.mirror_writes.hydrate import hydrate
from fact.core.github.app import GitHubApp
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Refreshed:
    row: MirroredTask | None  # None: GitHub has no such task (it left the mirror), or no task needs it
    changed: str | None  # the project whose pool to fill: what `start_next` reads of the task changed; else None


async def rehydrate(session: AsyncSession, app: GitHubApp, synced: SyncedRepos, key: str) -> Refreshed:
    """
    Hydrate issue `key` and commit; a GitHub error (`GitHubError`, `httpx.HTTPError`) is raised as it is.

    A write conflict with another writer of the same rows (the sync inserting the same new row, or a deadlock) reads
    the issue again and writes it over what that writer left, a bounded number of times (`fact.api.mirror.conflicts`).
    """
    before = await store.find_bare(session, key)
    was, project = seen(before), before.project if before else None
    row = await committed(session, lambda: hydrate(session, app, synced, key))
    after = await store.find_bare(session, key)
    project = project or (after.project if after else None)
    return Refreshed(row, project if project is not None and seen(after) != was else None)


async def forget(session: AsyncSession, key: str) -> str | None:
    """Take issue `key` out of the mirror (transferred away: kept, closed, with runs); return its project, None if not mirrored. The caller commits."""
    row = await store.find_bare(session, key)
    if row is None:
        return None
    await load_links(session, [row])
    project, before = row.project, references(row)
    await store.remove(session, row, "transferred")
    await refresh(session, [key], before)
    return project
