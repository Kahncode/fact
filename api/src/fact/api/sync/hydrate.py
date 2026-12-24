"""
The hydrate phase: re-read the mirrored rows from GitHub, oldest `relations_synced_at` first, and confirm the missing.

GitHub does not bump `updated_at` when a blocked-by link or a sub-issue is added, so the changes phase cannot see
them, nor an issue deleted or transferred away. Each round takes the oldest rows not read within
`task_sync.hydrate_max_age_seconds`, or `task_sync.hydrate_closed_max_age_seconds` for a closed one (the mirror keeps
every closed task, so each pass would re-read the whole history), never read first, reads each repository's share in
one GraphQL query (`nodes`, at most 100), then writes what came back, until no row is due or the
time box is up; the next pass goes on from the oldest rows. A repository under the rate floor, or one the App cannot reach or read, is left for a later
pass. Before those rounds, every open ready issue whose trust is not decided (a permission lookup failed, or GitHub
had not shown its `fact:ready` label event yet: `fact.api.mirror.trust`) is read once more, whatever its age, so it
runs at the next pass that can decide rather than at its next re-read.

It is `fact.api.mirror.hydrate` over many rows. A row the batch did not return is not removed on that: it is read
again alone, and only an issue GitHub confirms is gone (or moved to another key) leaves the mirror (`store.remove`: a
row a run references stays, closed). Read as found, it is upserted; a failed second read leaves the row for a later
pass. Rows are only ever upserted with the project that syncs
their repository (`SyncedRepos`, the last known repositories of a project whose config could not be read included).

Every GitHub read of a batch (the batch, the single reads, the trust lookups) is done before its first write, with no
transaction open, and each row is then written and committed in a transaction of its own: the webhook and
`POST /tasks/{key}/hydrate` write the same rows in their own order, and a lock held across a GitHub call, or over a
hundred rows, is what made them deadlock. A write that meets another writer (`fact.api.mirror.conflicts`: the same new
row, or a deadlock) is rolled back and written again; one that keeps conflicting is logged
(`task_sync_hydrate_conflict`), left for the next pass and not taken again this pass, so a round cannot spin on it.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx
from fact.api.mirror.conflicts import committed, is_conflict
from fact.api.mirror.graphql import BATCH, Wanted, read_batch, read_one
from fact.api.mirror.issue import Issue
from fact.api.mirror.store import find, remove, upsert
from fact.api.mirror.trust import judge
from fact.api.sync.budget import SyncContext
from fact.api.sync.github import repo_client
from fact.core.github import GitHubError, GitHubNotFoundError
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fact.core.tasks.github_fields import READY_LABEL
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


@dataclass
class Hydrated:
    read: int = 0
    gone: list[str] = field(default_factory=list)  # confirmed gone at GitHub, or moved to another key
    finished: bool = True  # False: the time box cut it
    skipped: set[str] = field(default_factory=set)  # repositories left for a later pass
    conflicted: set[str] = field(default_factory=set)  # lower-cased keys whose writes kept conflicting: the next pass


async def _scope(ctx: SyncContext, repos: set[str] | None) -> ColumnElement[bool]:
    """
    Match the rows this pass reads: every one of a repository, or those of `repos` (a first sync's).

    A repository only quiet projects read (`SyncedRepos.asleep`) is left alone, but for the issues another project's
    tasks name, whose state those wait on. Repositories are compared case-insensitively.
    """
    repo, asleep = func.lower(MirroredTask.repo), ctx.synced.asleep
    if repos is not None:
        return repo.in_({r.lower() for r in repos})
    if not asleep:
        return MirroredTask.repo.is_not(None)
    names = select(MirroredTask.parent, MirroredTask.sub_issues, MirroredTask.blockers, MirroredTask.depends_on).where(
        MirroredTask.minimal.is_(False), or_(MirroredTask.repo.is_(None), repo.not_in(asleep))
    )
    named: set[str] = set()
    for parent, *lists in (await ctx.session.execute(names)).all():
        named.update(key.lower() for key in [parent, *(k for keys in lists for k in keys or [])] if key)
    awake = and_(MirroredTask.minimal.is_(False), repo.not_in(asleep))
    return and_(MirroredTask.repo.is_not(None), or_(awake, func.lower(MirroredTask.key).in_(named)))


@dataclass(frozen=True)
class _Cutoffs:
    """A row last read before its cutoff is due."""

    closed: datetime
    other: datetime  # open, or its state not read yet


async def _due(
    session: AsyncSession, cutoffs: _Cutoffs, found: Hydrated, scope: ColumnElement[bool]
) -> list[MirroredTask]:
    read, closed = MirroredTask.relations_synced_at, MirroredTask.state.is_not_distinct_from("closed")
    query = (
        select(MirroredTask)
        .where(scope)
        .where(or_(read.is_(None), and_(closed, read < cutoffs.closed), and_(~closed, read < cutoffs.other)))
        .order_by(read.asc().nulls_first(), MirroredTask.id)
        .limit(BATCH)
    )
    if found.skipped:
        query = query.where(MirroredTask.repo.not_in(found.skipped))
    if found.conflicted:  # a row this pass gave up writing is not read again until the next
        query = query.where(func.lower(MirroredTask.key).not_in(found.conflicted))
    return list(await session.scalars(query))


async def _undecided(
    session: AsyncSession, before: datetime, found: Hydrated, scope: ColumnElement[bool]
) -> list[MirroredTask]:
    """Return the open ready issues whose trust is not decided, not read since `before`."""
    query = (
        select(MirroredTask)
        .where(scope)
        .where(MirroredTask.minimal.is_(False), MirroredTask.state == "open")
        .where(MirroredTask.trust.is_(None), MirroredTask.relations_synced_at < before)
        .order_by(MirroredTask.id)
    )
    rows = await session.scalars(query)
    ready = [r for r in rows if r.repo not in found.skipped and READY_LABEL in (n.lower() for n in r.labels or [])]
    return ready[:BATCH]


@dataclass(frozen=True)
class _Read:
    key: str  # the row's key
    issue: Issue | None  # as GitHub has it now, its trust judged; None: GitHub has none


async def _read_repo(ctx: SyncContext, repo: str, wanted: list[Wanted]) -> list[_Read]:
    """Read the rows' issues from GitHub, each judged; a failed read raises."""
    async with repo_client(ctx.app, repo, ctx.budgets) as client:
        batch = await read_batch(client, wanted)
        reads = []
        for want in wanted:
            issue = batch.get(want.key.lower())
            if issue is None:  # not returned: ask GitHub for this one alone before it goes
                issue = await read_one(client, want.key)  # None: GitHub has none; a failed read raises
            reads.append(_Read(want.key, None if issue is None else await judge(client, ctx.app, issue)))
    return reads


async def _write(ctx: SyncContext, read: _Read, now: datetime) -> bool:
    """Write one read to the mirror; return whether its row left (deleted, or transferred: its key went)."""
    issue, gone = read.issue, read.issue is None or read.issue.key.lower() != read.key.lower()
    if gone and (row := await find(ctx.session, read.key)) is not None:
        await remove(ctx.session, row, "deleted" if issue is None else "transferred")
    if issue is not None:
        await upsert(ctx.session, issue, ctx.synced.project_of(issue.repo), now)
    return gone


async def _write_all(ctx: SyncContext, reads: list[_Read], found: Hydrated) -> None:
    """Write each read in a transaction of its own; one that keeps conflicting is left for the next pass."""
    now = datetime.now(UTC)
    for read in reads:
        try:
            gone = await committed(ctx.session, partial(_write, ctx, read, now))
        except DBAPIError as exc:
            if not is_conflict(exc):
                raise
            log.warning("task_sync_hydrate_conflict", task_key=read.key, error=str(exc))
            found.conflicted.add(read.key.lower())
            continue
        found.read += 1
        if gone:
            found.gone.append(read.key)


async def _round(ctx: SyncContext, repo: str, wanted: list[Wanted], found: Hydrated) -> None:
    """Read one repository's share of a round from GitHub, then write it."""
    session, budgets = ctx.session, ctx.budgets
    if not await ctx.claim(repo):  # a first sync reads it: it reads its rows itself
        found.skipped.add(repo)
        return
    if budgets.low(repo, "graphql"):
        log.info("task_sync_rate_floor", repo=repo, budgets=budgets.of(repo))
        found.skipped.add(repo)
        return
    await session.commit()  # no transaction is open while GitHub answers
    try:
        await _write_all(ctx, await _read_repo(ctx, repo, wanted), found)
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


def _by_repo(rows: list[MirroredTask]) -> dict[str, list[Wanted]]:
    """Each repository's share of the rows, read now: a rollback in a round expires every row the session holds."""
    by_repo: dict[str, list[Wanted]] = defaultdict(list)
    for row in rows:
        by_repo[row.repo or ""].append(Wanted(row.key, row.node_id))
    return by_repo


async def hydrate_due(
    ctx: SyncContext, max_age: timedelta, closed_max_age: timedelta, repos: set[str] | None = None
) -> Hydrated:
    """
    Re-read due rows until none is left or the time box is up, committing each row's write on its own.

    `closed_max_age` is a closed row's age, `max_age` every other's. `repos`: only the rows of these repositories (a
    first sync's); None: every row (`_scope`).
    """
    found = Hydrated()
    start = datetime.now(UTC)
    cutoffs = _Cutoffs(closed=start - closed_max_age, other=start - max_age)
    scope = await _scope(ctx, repos)
    for repo, wanted in _by_repo(await _undecided(ctx.session, start, found, scope)).items():
        await _round(ctx, repo, wanted, found)
    while True:
        if ctx.deadline.passed():
            found.finished = False
            break
        due = await _due(ctx.session, cutoffs, found, scope)
        if not due:
            break
        for repo, wanted in _by_repo(due).items():
            await _round(ctx, repo, wanted, found)
    return found
