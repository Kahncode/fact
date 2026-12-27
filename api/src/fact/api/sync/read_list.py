"""
Read the to-read list (`fact.api.mirror.to_read`): the issues of one repository, in batches, saved as they are read.

The API reads the repositories of an issue webhook right after its answer (`read_and_start`); the sync service reads what
is left every few seconds (a restart, a failed read), and what its passes put there. All run `read_repo`: while the
repository has an issue due, it takes the repository's lease (`fact.api.sync.lease`), so one batch of it is read at a
time across processes, reads up to 100 issues in one GraphQL query, saves what differs with what it moves, and takes them
off the list in the same transaction. Whoever finds the lease held leaves: its holder looks at the list again after
releasing it, so an issue added meanwhile is never left behind.

GitHub is read with no transaction open. An issue the batch did not return is read alone: only one GitHub confirms is
gone, or moved to another key, leaves the mirror. An issue the mirror does not follow (in no project's task
repository and named by no task) is taken off unread. A failed read puts its issues off (`to_read.put_off`) and ends
the reading of that repository for now. A batch whose save keeps meeting another writer (`fact.api.mirror.conflicts`) is
saved issue by issue, and an issue that still does is put off.
"""

import hashlib
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass, field
from datetime import datetime

import httpx
from fact.api.human_tasks import notify_due
from fact.api.mirror import store, to_read
from fact.api.mirror.conflicts import committed, is_conflict
from fact.api.mirror.graphql import BATCH, Wanted, read_batch, read_one
from fact.api.mirror.issue import Issue
from fact.api.mirror.repos import SyncedRepos, learn, link_repos, synced_repos
from fact.api.mirror.save import Saved, save_issues
from fact.api.mirror.to_read import Listed
from fact.api.mirror.trust import judge
from fact.api.projects import registry
from fact.api.sync.budget import Budgets
from fact.api.sync.github import repo_client
from fact.api.sync.lease import Lease, is_held
from fact.api.sync.renewal import LostHoldError, holder_id
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.settings import Settings
from fact.core.task_mirror_models import TaskCursor
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)


@dataclass(frozen=True)
class ListReader:
    """What reading the list works with, the same in the API and the sync service."""

    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    app: GitHubApp
    rate_floor: int = 0  # leave a repository whose GraphQL budget is under it; the API reads whatever is left
    stopped: Callable[[], bool] = lambda: False  # asked between batches: a time box, a service that stops
    synced: SyncedRepos | None = None  # who syncs what, as one project's pass knows it; None: every config is read


@dataclass
class ListRead:
    read: int = 0  # issues saved
    gone: list[str] = field(default_factory=list)  # confirmed gone at GitHub, or moved to another key
    woken: set[str] = field(default_factory=set)  # projects where something `start_next` reads changed
    failed: bool = False  # a read or a save failed: what it was about stays on the list

    def add(self, other: ListRead) -> None:
        self.read += other.read
        self.gone += other.gone
        self.woken |= other.woken
        self.failed |= other.failed


@dataclass(frozen=True)
class _Read:
    item: Listed
    issue: Issue | None  # as GitHub has it now, its trust judged; None: GitHub has none

    @property
    def gone(self) -> str | None:
        """Why the issue is no longer under its key; None: it is."""
        if self.issue is None:
            return "deleted"
        return "transferred" if self.issue.key.lower() != self.item.key else None


def lease_name(repo: str) -> str:
    """Name the lease under which `repo`'s issues are read: a hash, as a repository's name may be too long."""
    return f"to_read:{hashlib.sha256(repo.lower().encode()).hexdigest()[:32]}"


async def _nobody(_projects: set[str]) -> None:
    return


async def read_repo(reader: ListReader, repo: str, woke: Callable[[set[str]], Awaitable[None]] = _nobody) -> ListRead:
    """
    Read the issues of `repo` that are due, batch after batch, until none is, one failed or another reader has it.

    `woke` is called after each batch, outside the lease, with the projects whose pools to fill.
    """
    done, budgets = ListRead(), Budgets(reader.rate_floor)
    async with reader.sessions() as session:
        seen = await session.scalar(select(TaskCursor.budgets).where(func.lower(TaskCursor.repo) == repo.lower()))
        budgets.load(repo, seen)
    while not reader.stopped() and not budgets.low(repo, "graphql"):
        async with reader.sessions() as session:
            if not await to_read.is_due(session, repo, utcnow()):
                return done
            if await is_held(session, lease_name(repo)):  # a burst's others: only read, never written
                return done
        lease = Lease(reader.sessions, lease_name(repo), holder_id())
        if not await lease.acquire(repo.lower()):
            return done
        try:
            async with lease.held():
                batch = await _batch(reader, repo, budgets)
        except LostHoldError:  # another reader took it over
            return done
        finally:
            await lease.release()
        done.add(batch)
        if batch.woken:
            await woke(batch.woken)
        if batch.failed:
            return done
    return done


async def _batch(reader: ListReader, repo: str, budgets: Budgets) -> ListRead:
    """Read and save the repository's next batch; a failure is logged and its issues put off."""
    async with reader.sessions() as session:
        items = await to_read.take(session, repo, utcnow(), BATCH)
    if not items:
        return ListRead()
    try:
        return await _read_and_save(reader, repo, items, budgets)
    except (GitHubError, httpx.HTTPError) as exc:
        log.warning("tasks_to_read_failed", repo=repo, issues=len(items), error=str(exc))
    except Exception:
        log.exception("tasks_to_read_error", repo=repo, issues=len(items))
    await _put_off(reader, items)
    return ListRead(failed=True)


async def _put_off(reader: ListReader, items: Collection[Listed]) -> None:
    async with reader.sessions() as session:
        await to_read.put_off(session, items, utcnow())
        await session.commit()


async def _read_and_save(reader: ListReader, repo: str, items: list[Listed], budgets: Budgets) -> ListRead:
    refs = await registry(reader.sessions) if reader.synced is None else []
    async with reader.sessions() as session:
        synced = reader.synced or await synced_repos(session, reader.settings, refs, reader.app)
        await learn(session, synced, [repo])
        rows = await store.find_many(session, [item.key for item in items])
        links = await link_repos(session)
    follows_all = synced.project_of(repo) is not None
    wanted = [
        Wanted(item.key, row.node_id if row else None)
        for item in items
        if (row := rows.get(item.key)) is not None or follows_all
    ]
    asked_at = utcnow()
    issues = await _from_github(reader, repo, wanted, budgets, links) if wanted else {}
    reads = [_Read(item, issues[item.key]) for item in items if item.key in issues]
    unfollowed = [item for item in items if item.key not in issues]
    async with reader.sessions() as session:
        done = await _save(reader, session, reads, synced, asked_at)
        await to_read.take_off(session, unfollowed)
        if seen := budgets.of(repo):
            cursor = update(TaskCursor).where(func.lower(TaskCursor.repo) == repo.lower())
            await session.execute(cursor.values(budgets=seen).execution_options(synchronize_session=False))
        await session.commit()
    return done


async def _from_github(
    reader: ListReader, repo: str, wanted: list[Wanted], budgets: Budgets, links: list[str]
) -> dict[str, Issue | None]:
    """Read the issues from GitHub, each judged, by lower-cased key; a failed read raises."""
    async with repo_client(reader.app, repo, budgets, links) as client:
        batch = await read_batch(client, wanted)
        for key in [key for key, issue in batch.items() if issue is None]:
            batch[key] = await read_one(client, key)  # not returned: asked for alone before it goes
        return {key: None if issue is None else await judge(client, reader.app, issue) for key, issue in batch.items()}


async def _save(
    reader: ListReader, session: AsyncSession, reads: list[_Read], synced: SyncedRepos, asked_at: datetime
) -> ListRead:
    """Save the batch and take it off the list; one that keeps conflicting is saved issue by issue."""
    done, batches = ListRead(), [reads] if reads else []
    while batches:
        batch = batches.pop()
        try:
            saved = await committed(session, lambda batch=batch: _write(session, batch, synced, asked_at))
        except DBAPIError as exc:
            if not is_conflict(exc):
                raise
            if len(batch) > 1:
                batches = [[read] for read in batch]
                continue
            log.warning("tasks_to_read_conflict", task_key=batch[0].item.key, error=str(exc))
            await _put_off(reader, [batch[0].item])
            done.failed = True
            continue
        _log_corrections(batch, saved)
        done.add(ListRead(len(batch), [read.item.key for read in batch if read.gone], saved.woken))
    return done


async def _write(session: AsyncSession, reads: list[_Read], synced: SyncedRepos, asked_at: datetime) -> Saved:
    gone = {read.item.key: read.gone for read in reads if read.gone is not None}
    issues = [read.issue for read in reads if read.issue is not None]
    saved = await save_issues(session, issues, synced, asked_at, gone=gone, mark_unchanged=False)
    await notify_due(session, asked_at, saved.rows)  # a human task these held, or one of them, may be due now
    await to_read.take_off(session, [read.item for read in reads])
    return saved


def _log_corrections(reads: list[_Read], saved: Saved) -> None:
    """Log what the comparison alone found, now that it is corrected: a difference no webhook told."""
    for read in reads:
        fields = {read.gone} if read.gone else saved.differs.get(read.item.key)
        if read.item.by_comparison and fields:
            log_correction(read.item.key, fields)


def log_correction(key: str, fields: Collection[str]) -> None:
    """Log one task the comparison corrected, so that what the webhooks miss can be counted."""
    log.info("task_sync_corrected", task_key=key, fields=sorted(fields))
