"""
The hydrate phase: re-read the mirrored rows from GitHub, oldest `relations_synced_at` first, and confirm the missing.

GitHub does not bump `updated_at` when a blocked-by link or a sub-issue is added, so the changes phase cannot see
them, nor an issue deleted or transferred away. Each round takes the oldest rows not read within
`task_sync.hydrate_max_age_seconds`, or `task_sync.hydrate_closed_max_age_seconds` for a closed one (the mirror keeps
every closed task, so each pass would re-read the whole history), never read first, reads each repository's share in
one GraphQL query (`nodes`, at most 100), then writes what came back, until no row is due or the time box is up; the
next pass goes on from the oldest rows. A repository under the rate floor, or one the App cannot reach or read, is left
for a later pass. Before those rounds, every open ready issue whose trust is not decided (a permission lookup failed, or GitHub
had not shown its `fact:ready` label event yet: `fact.api.mirror.trust`) is read once more, whatever its age, so it
runs at the next pass that can decide rather than at its next re-read.

It is `fact.api.mirror.hydrate` over many rows. A row the batch did not return is not removed on that: it is read
again alone, and only an issue GitHub confirms is gone (or moved to another key) leaves the mirror (`store.remove`: a
row a run references stays, closed). Read as found, it is saved; a failed second read leaves the row for a later
pass. Rows are only ever saved with the project that syncs
their repository (`SyncedRepos`, the last known repositories of a project whose config could not be read included).

Every GitHub read of a batch (the batch, the single reads, the trust lookups) is done before its first write, with no
transaction open, and the batch is then saved in one short transaction (`fact.api.mirror.save`): only what differs is
written, and its rows are locked in one order. A save that meets another writer (`fact.api.mirror.conflicts`: the same
new row, or a deadlock) is rolled back and done again; when it keeps conflicting, each issue is saved in a transaction
of its own, and one that conflicts even so is logged (`task_sync_hydrate_conflict`), left for the next pass and not
taken again this pass, so a round cannot spin on it.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from fact.api.mirror.compute import labels_name
from fact.api.mirror.conflicts import committed, is_conflict
from fact.api.mirror.graphql import BATCH, Wanted, read_batch, read_one
from fact.api.mirror.issue import Issue
from fact.api.mirror.links import named_by
from fact.api.mirror.save import save_issues
from fact.api.mirror.trust import judge
from fact.api.quiet import is_quiet
from fact.api.sync.budget import SyncContext
from fact.api.sync.github import repo_client
from fact.core.enums import ProjectStatus
from fact.core.github import GitHubError, GitHubNotFoundError
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fact.core.tasks.github_fields import READY_LABEL
from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select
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


def _own(ctx: SyncContext) -> ColumnElement[bool]:
    """Match the rows of the repositories the pass reads, and the project's own of any other (it moved to another)."""
    mine = func.lower(MirroredTask.repo).in_([repo.lower() for repo in ctx.repos])
    return and_(MirroredTask.repo.is_not(None), or_(mine, MirroredTask.project == ctx.project))


def _named(ctx: SyncContext) -> ColumnElement[bool]:
    """
    Match the issues the project's tasks name in repositories no awake project syncs.

    Their state is what those tasks wait on, and no other pass reads it.
    """
    repo = func.lower(MirroredTask.repo)
    # a project whose config no pass read yet still reads its own rows
    own = and_(Project.task_repo.is_(None), MirroredTask.project == Project.name)
    synced = exists().where(
        or_(func.lower(Project.task_repo) == repo, own),
        Project.name != ctx.project,
        Project.status == ProjectStatus.ACTIVE,
    )
    return and_(
        func.lower(MirroredTask.key).in_(named_by(ctx.project)),
        MirroredTask.repo.is_not(None),
        repo.not_in([each.lower() for each in ctx.repos]),
        ~synced.where(not_(is_quiet())),
    )


@dataclass(frozen=True)
class _Cutoffs:
    """A row last read before its cutoff is due."""

    closed: datetime
    other: datetime  # open, or its state not read yet


_Due = list[tuple[str, Wanted]]  # each row to read, by its repository


async def _due(session: AsyncSession, cutoffs: _Cutoffs, found: Hydrated, scope: ColumnElement[bool]) -> _Due:
    read, closed = MirroredTask.relations_synced_at, MirroredTask.state.is_not_distinct_from("closed")
    query = (
        select(MirroredTask.repo, MirroredTask.key, MirroredTask.node_id)
        .where(scope)
        .where(or_(read.is_(None), and_(closed, read < cutoffs.closed), and_(~closed, read < cutoffs.other)))
        .order_by(read.asc().nulls_first(), MirroredTask.id)
        .limit(BATCH)
    )
    if found.skipped:
        query = query.where(MirroredTask.repo.not_in(found.skipped))
    if found.conflicted:  # a row this pass gave up writing is not read again until the next
        query = query.where(func.lower(MirroredTask.key).not_in(found.conflicted))
    return [(repo or "", Wanted(key, node_id)) for repo, key, node_id in await session.execute(query)]


async def _undecided(session: AsyncSession, before: datetime, scope: ColumnElement[bool]) -> _Due:
    """Return the open ready issues whose trust is not decided, not read since `before`."""
    query = (
        select(MirroredTask.repo, MirroredTask.key, MirroredTask.node_id)
        .where(scope)
        .where(MirroredTask.minimal.is_(False), MirroredTask.state == "open", labels_name(READY_LABEL))
        .where(MirroredTask.trust.is_(None), MirroredTask.relations_synced_at < before)
        .order_by(MirroredTask.id)
        .limit(BATCH)
    )
    return [(repo or "", Wanted(key, node_id)) for repo, key, node_id in await session.execute(query)]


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


async def _write(ctx: SyncContext, reads: list[_Read], now: datetime) -> list[str]:
    """Save the reads to the mirror and commit; return the keys whose row left (deleted, or transferred)."""
    gone = {r.key: "deleted" if r.issue is None else "transferred" for r in reads if _left(r)}
    issues = [r.issue for r in reads if r.issue is not None]
    await committed(ctx.session, lambda: save_issues(ctx.session, issues, ctx.synced, now, gone=gone))
    return list(gone)


def _left(read: _Read) -> bool:
    return read.issue is None or read.issue.key.lower() != read.key.lower()


async def _write_all(ctx: SyncContext, reads: list[_Read], now: datetime, found: Hydrated) -> None:
    """Save the batch; one that keeps conflicting is saved issue by issue, and those that still do are left."""
    batches = [reads]
    while batches:
        batch = batches.pop()
        try:
            gone = await _write(ctx, batch, now)
        except DBAPIError as exc:
            if not is_conflict(exc):
                raise
            if len(batch) > 1:
                batches = [[read] for read in batch]
                continue
            log.warning("task_sync_hydrate_conflict", task_key=batch[0].key, error=str(exc))
            found.conflicted.add(batch[0].key.lower())
            continue
        found.read += len(batch)
        found.gone += gone


async def _round(ctx: SyncContext, repo: str, wanted: list[Wanted], found: Hydrated) -> None:
    """Read one repository's share of a round from GitHub, then write it."""
    session, budgets = ctx.session, ctx.budgets
    if budgets.low(repo, "graphql"):
        log.info("task_sync_rate_floor", repo=repo, budgets=budgets.of(repo))
        found.skipped.add(repo)
        return
    await session.commit()  # no transaction is open while GitHub answers
    asked_at = datetime.now(UTC)
    try:
        await _write_all(ctx, await _read_repo(ctx, repo, wanted), asked_at, found)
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


def _by_repo(due: _Due) -> dict[str, list[Wanted]]:
    """Each repository's share of the rows."""
    by_repo: dict[str, list[Wanted]] = defaultdict(list)
    for repo, wanted in due:
        by_repo[repo].append(wanted)
    return by_repo


async def hydrate_due(ctx: SyncContext, max_age: timedelta, closed_max_age: timedelta) -> Hydrated:
    """
    Re-read the project's due rows, then those only its tasks name, until none is left or the time box is up.

    Each batch is committed. `closed_max_age` is a closed row's age, `max_age` every other's.
    """
    found = Hydrated()
    start = datetime.now(UTC)
    cutoffs = _Cutoffs(closed=start - closed_max_age, other=start - max_age)
    for repo, wanted in _by_repo(await _undecided(ctx.session, start, _own(ctx))).items():
        await _round(ctx, repo, wanted, found)
    for scope in (_own(ctx), _named(ctx)):
        while due := await _due(ctx.session, cutoffs, found, scope):
            if ctx.deadline.passed():
                found.finished = False
                return found
            for repo, wanted in _by_repo(due).items():
                await _round(ctx, repo, wanted, found)
    return found
