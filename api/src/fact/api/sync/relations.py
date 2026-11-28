"""
The relations phase: re-read the relations, state and existence of mirrored rows, oldest `relations_synced_at` first.

GitHub does not bump `updated_at` when a blocked-by link or a sub-issue is added, so the changes phase cannot see
them. Each round takes the oldest rows not read within `task_sync.relations_max_age_seconds` (never read first), reads
each repository's share in one GraphQL query (`nodes`, at most 100), upserts what came back, deletes what GitHub no
longer has and commits, until no row is due or the time box is up; the next pass goes on from the oldest rows. A
repository under the rate floor, or one the App cannot reach or read, is left for a later pass.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from fact.api.mirror.graphql import BATCH, Wanted, read_batch
from fact.api.mirror.store import delete, upsert
from fact.api.sync.budget import SyncContext
from fact.api.sync.github import repo_client
from fact.core.github import GitHubError, GitHubNotFoundError
from fact.core.logging import get_logger
from fact.core.models import MirroredTask, TaskCursor
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass
class Relations:
    read: int = 0
    deleted: list[str] = field(default_factory=list)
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


async def _read_repo(ctx: SyncContext, repo: str, rows: list[MirroredTask], found: Relations) -> None:
    session = ctx.session
    async with repo_client(ctx.app, repo, ctx.budgets) as client:
        read = await read_batch(client, [Wanted(r.key, r.node_id) for r in rows])
    now = datetime.now(UTC)
    for row in rows:
        issue = read.get(row.key.lower())
        if issue is None or issue.key.lower() != row.key.lower():  # deleted, or transferred: its key went
            found.deleted.append(row.key)
            await delete(session, row)
        if issue is not None:
            await upsert(session, issue, ctx.synced.project_of(issue.repo), now)
    found.read += len(rows)


async def _round(ctx: SyncContext, repo: str, rows: list[MirroredTask], found: Relations) -> bool:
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
        log.warning("task_sync_relations_conflict", repo=repo, error=str(exc))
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


async def read_relations(ctx: SyncContext, max_age: timedelta) -> Relations:
    """Re-read due rows until none is left or the time box is up, committing after each repository's batch."""
    found = Relations()
    cutoff = datetime.now(UTC) - max_age
    while True:
        if ctx.deadline.passed():
            found.finished = False
            break
        due = await _due(ctx.session, cutoff, found.skipped)
        if not due:
            break
        by_repo: dict[str, list[MirroredTask]] = defaultdict(list)
        for row in due:
            by_repo[row.repo or ""].append(row)
        for repo, rows in by_repo.items():
            if not await _round(ctx, repo, rows, found):
                break
    return found
