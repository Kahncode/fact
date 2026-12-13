"""
The hydrate phase: re-read the mirrored rows from GitHub, oldest `relations_synced_at` first, and confirm the missing.

GitHub does not bump `updated_at` when a blocked-by link or a sub-issue is added, so the changes phase cannot see
them, nor an issue deleted or transferred away. Each round takes the oldest rows not read within
`task_sync.hydrate_max_age_seconds` (never read first), reads each repository's share in one GraphQL query (`nodes`,
at most 100), upserts what came back and commits, until no row is due or the time box is up; the next pass goes on
from the oldest rows. A repository under the rate floor, or one the App cannot reach or read, is left for a later
pass. Before those rounds, every open ready issue whose trust is not decided (a permission lookup failed, or GitHub
had not shown its `fact:ready` label event yet: `fact.api.mirror.trust`) is read once more, whatever its age, so it
runs at the next pass that can decide rather than at its next re-read.

It is `fact.api.mirror.hydrate` over many rows. A row the batch did not return is not removed on that: it is read
again alone, and only an issue GitHub confirms is gone (or moved to another key) leaves the mirror (`store.remove`: a
row a run references stays, closed). Read as found, it is upserted; a failed second read leaves the row for a later
pass. Rows are only ever upserted with the project that syncs
their repository (`SyncedRepos`, the last known repositories of a project whose config could not be read included).
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from fact.api.mirror.graphql import BATCH, Wanted, read_batch, read_one
from fact.api.mirror.store import remove, upsert
from fact.api.mirror.trust import judge
from fact.api.sync.budget import SyncContext
from fact.api.sync.github import repo_client
from fact.core.github import GitHubError, GitHubNotFoundError
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fact.core.tasks.github_fields import READY_LABEL
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass
class Hydrated:
    read: int = 0
    gone: list[str] = field(default_factory=list)  # confirmed gone at GitHub, or moved to another key
    finished: bool = True  # False: the time box cut it
    skipped: set[str] = field(default_factory=set)  # repositories left for a later pass


async def _due(session: AsyncSession, cutoff: datetime, skipped: set[str]) -> list[MirroredTask]:
    query = (
        select(MirroredTask)
        .where(MirroredTask.repo.is_not(None))
        .where(or_(MirroredTask.relations_synced_at.is_(None), MirroredTask.relations_synced_at < cutoff))
        .order_by(MirroredTask.relations_synced_at.asc().nulls_first(), MirroredTask.id)
        .limit(BATCH)
    )
    if skipped:
        query = query.where(MirroredTask.repo.not_in(skipped))
    return list(await session.scalars(query))


async def _undecided(session: AsyncSession, before: datetime, skipped: set[str]) -> list[MirroredTask]:
    """Return the open ready issues whose trust is not decided, not read since `before`."""
    query = (
        select(MirroredTask)
        .where(MirroredTask.repo.is_not(None), MirroredTask.minimal.is_(False), MirroredTask.state == "open")
        .where(MirroredTask.trust.is_(None), MirroredTask.relations_synced_at < before)
        .order_by(MirroredTask.id)
    )
    rows = await session.scalars(query)
    ready = [r for r in rows if r.repo not in skipped and READY_LABEL in (n.lower() for n in r.labels or [])]
    return ready[:BATCH]


async def _read_repo(ctx: SyncContext, repo: str, rows: list[MirroredTask], found: Hydrated) -> None:
    session = ctx.session
    async with repo_client(ctx.app, repo, ctx.budgets) as client:
        read = await read_batch(client, [Wanted(r.key, r.node_id) for r in rows])
        now = datetime.now(UTC)
        for row in rows:
            issue = read.get(row.key.lower())
            if issue is None:  # not returned: ask GitHub for this one alone before it goes
                issue = await read_one(client, row.key)  # None: GitHub has none; a failed read raises
            if issue is None or issue.key.lower() != row.key.lower():  # deleted, or transferred: its key went
                found.gone.append(row.key)
                await remove(session, row, "deleted" if issue is None else "transferred")
            if issue is not None:
                issue = await judge(client, ctx.app, issue)
                await upsert(session, issue, ctx.synced.project_of(issue.repo), now)
    found.read += len(rows)


async def _round(ctx: SyncContext, repo: str, rows: list[MirroredTask], found: Hydrated) -> bool:
    """Read one repository's share of a round and commit; return False when the round must start again."""
    session, budgets = ctx.session, ctx.budgets
    if budgets.low(repo, "graphql"):
        log.info("task_sync_rate_floor", repo=repo, budgets=budgets.of(repo))
        found.skipped.add(repo)
        return True
    try:
        await _read_repo(ctx, repo, rows, found)
    except IntegrityError as exc:  # hydrate made the same new row meanwhile: take the due rows again
        await session.rollback()
        log.warning("task_sync_hydrate_conflict", repo=repo, error=str(exc))
        return False
    except GitHubNotFoundError as exc:  # the App is not installed there
        log.warning("task_sync_repo_unreadable", repo=repo, error=str(exc))
        found.skipped.add(repo)
    except (GitHubError, httpx.HTTPError) as exc:  # a denied token, a failed query: the others go on
        log.warning("task_sync_repo_failed", repo=repo, error=str(exc))
        found.skipped.add(repo)
    cursor = await session.get(TaskCursor, repo)
    if cursor is not None:  # a task repository: the next pass knows its GraphQL budget too
        cursor.budgets = budgets.of(repo)
    await session.commit()
    return True


def _by_repo(rows: list[MirroredTask]) -> dict[str, list[MirroredTask]]:
    by_repo: dict[str, list[MirroredTask]] = defaultdict(list)
    for row in rows:
        by_repo[row.repo or ""].append(row)
    return by_repo


async def hydrate_due(ctx: SyncContext, max_age: timedelta) -> Hydrated:
    """Re-read due rows until none is left or the time box is up, committing after each repository's batch."""
    found = Hydrated()
    start = datetime.now(UTC)
    cutoff = start - max_age
    for repo, rows in _by_repo(await _undecided(ctx.session, start, found.skipped)).items():
        await _round(ctx, repo, rows, found)
    while True:
        if ctx.deadline.passed():
            found.finished = False
            break
        due = await _due(ctx.session, cutoff, found.skipped)
        if not due:
            break
        for repo, rows in _by_repo(due).items():
            if not await _round(ctx, repo, rows, found):
                break
    return found
