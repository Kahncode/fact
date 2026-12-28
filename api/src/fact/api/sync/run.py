"""
One sync pass over one project: the schedules, the changes, the comparison, the to-read list, the actions, the pull requests.

The project's `.fact/schedules/` is read whole (`fact.api.sync.schedules`), and its Temporal Schedules are brought in
step with the rows it leaves (`fact.api.schedule_firing`), given a Temporal connection. A project whose first sync is
asked for has its repository read whole first (`fact.api.sync.first_sync_run`), in place of the changes, the comparison and
the list.

The pull requests phase reads the open change sets of its finished runs again (`fact.api.sync.pull_requests`). The
access phase reads again from GitHub each of its `project_access` rows older than `access.ttl`, the oldest first, within
the time box and unless its home's installation is under `task_sync.rate_floor` (`fact.api.project_access`), so a lost
collaborator or team delivery is corrected. The pass ends with the notification sweep: it resolves what no longer
applies (`fact.api.notification_sweep.resolve_stale`) and adds the `task_held` of every held task without one
(`fact.api.held_notifications.notify_held_tasks`; a human task once due, `fact.api.human_tasks.notify_due_of`) and the
`chat_open` of each forgotten chat holding a ready task (`fact.api.chat_open_notifications`), reads again the default
branch checks of each of its repositories whose record is older than its head or than a few minutes
(`fact.api.branch_checks.read_stale`, with the App), keeps its stored problems
(`fact.api.project_problem_inbox.keep_soon`: no runner, a pool or the project paused, a default branch red), and frees
the slot (or the request for one) of every run of its that ended still holding it (`fact.api.slots.free_ended`).

Every step reads that project's rows alone, with the few its tasks name. The foreman runs it as part of
`fact.api.foreman.project_pass.pass_project`, a quiet project's catch-up by itself (`fact.api.sync.catch_up`); both hold
the project meanwhile (`fact.api.sync.hold`).

The changes phase (`fact.api.sync.changes`) and what no event tells (`fact.api.sync.unannounced`) only add to the
to-read list; the comparison, once a day per repository (`fact.api.sync.compare`), saves the open tasks that differ and
adds those GitHub did not list. The pass then reads what is due on the list of those repositories
(`fact.api.sync.read_list`), so the actions see the mirror current. No closed task is read on a schedule.

Each save writes what differs with what it moves on other tasks, in one transaction (`fact.api.mirror_writes.save`): the pass
reads what is due and what changed, never the whole mirror. The time box is checked between pages and batches, so
a pass may overrun it by one request; what it did not reach, the next pass goes on with (the saved cursors, the
list). Each step's failure is logged and the pass goes on with the next one.

A write conflict with another writer of the mirror (the webhook, a hydrate: the same new row, or a Postgres deadlock,
`fact.api.mirror.conflicts`) never ends the pass: a phase or an action that meets one is rolled back and left for the
next pass. Any other database error is raised.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
from fact.api.branch_checks import read_stale
from fact.api.chat_open_notifications import notify_open_chats
from fact.api.held_notifications import notify_held_tasks
from fact.api.human_tasks import notify_due_of
from fact.api.mirror.conflicts import committed, is_conflict
from fact.api.mirror.repos import SyncedRepos, links_reach_all, project_repos
from fact.api.notification_sweep import resolve_stale
from fact.api.project_access import Limits, Refreshed, refresh_pairs, stale_pairs
from fact.api.project_problem_inbox import keep_soon
from fact.api.projects import is_onboarding, ref_of
from fact.api.schedule_firing import ScheduleSync, sync_schedules
from fact.api.slots import free_ended
from fact.api.sync.actions import close_finished_parents, hold_unreadable, hold_untrusted
from fact.api.sync.budget import Budgets, Deadline, SyncContext
from fact.api.sync.changes import Changes, read_changes
from fact.api.sync.compare import Compared, compare_repo
from fact.api.sync.first_sync_run import read_first
from fact.api.sync.pull_requests import PullRequests, read_pull_requests
from fact.api.sync.read_list import ListRead, ListReader, read_repo
from fact.api.sync.schedules import read_schedules_into_mirror
from fact.api.sync.unannounced import list_unannounced
from fact.api.temporal import TemporalConnection
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)


@dataclass
class SyncReport:
    changes: list[Changes] = field(default_factory=list)
    compared: list[Compared] = field(default_factory=list)
    listed: ListRead = field(default_factory=ListRead)  # what it read of the to-read list
    closed_parents: list[str] = field(default_factory=list)
    held: list[str] = field(default_factory=list)
    pull_requests: PullRequests | None = None
    resolved: int = 0  # notifications the sweep resolved
    held_notified: list[str] = field(default_factory=list)  # tasks held without a notification that got one
    chats_notified: list[str] = field(default_factory=list)  # tasks whose forgotten chat got its `chat_open`
    freed: list[str] = field(default_factory=list)  # ended runs whose slot the pass freed
    schedules: ScheduleSync | None = None  # what the pass changed in Temporal's Schedules; None: not reached
    finished: bool = True  # False: the time box cut it
    reconciled: list[str] = field(default_factory=list)  # workflow ids of open runs recorded ended from Temporal
    orphans: list[str] = field(default_factory=list)  # open workflows with no run row, terminated
    drifted: bool = False  # its benchmark `drift` cron started a fill
    started: list[str] = field(default_factory=list)  # workflow ids `start_next` started once the pass was done
    access: Refreshed | None = None  # the access rows past their ttl read again; None: not reached
    activated: bool = False  # it was onboarding and its `.fact/` is now valid
    analyses: list[str] = field(default_factory=list)  # run ids of the experiments' analyses started
    branches: list[str] = field(default_factory=list)  # repositories whose default branch checks were read again
    first_synced: bool = False  # its first sync was asked for, and is done
    retry_at: datetime | None = None  # its first sync failed: when it is tried again
    project_id: int = 0


async def _given_up(session: AsyncSession, exc: Exception) -> None:
    """Roll back a step that failed on GitHub or on a write conflict; any other database error is raised."""
    await session.rollback()
    if isinstance(exc, DBAPIError) and not is_conflict(exc):
        raise exc


async def _schedules(session: AsyncSession, settings: Settings, ref: ProjectRef, app: GitHubApp | None) -> None:
    try:
        await committed(session, lambda: read_schedules_into_mirror(session, settings, ref, app))
    except DBAPIError as exc:  # a write conflict: the next pass reads them again
        await _given_up(session, exc)
        log.warning("task_sync_schedules_conflict", project=ref.name, error=str(exc))


async def _changes(ctx: SyncContext, report: SyncReport) -> None:
    for repo in ctx.repos:
        if ctx.deadline.passed():
            report.finished = False
            return
        try:
            found = await read_changes(ctx, repo)
        except (GitHubError, httpx.HTTPError, DBAPIError) as exc:  # a write conflict: the next pass reads it again
            await _given_up(ctx.session, exc)
            log.warning("task_sync_changes_failed", repo=repo, error=str(exc))
            continue
        report.changes.append(found)
        report.finished &= found.finished


async def _compare(ctx: SyncContext, report: SyncReport) -> None:
    for repo in ctx.repos:
        if ctx.deadline.passed():
            report.finished = False
            return
        try:
            found = await compare_repo(ctx, repo)
        except (GitHubError, httpx.HTTPError, DBAPIError) as exc:  # the next pass goes on from its page
            await _given_up(ctx.session, exc)
            log.warning("task_sync_compare_failed", repo=repo, error=str(exc))
            continue
        report.compared.append(found)
        # under the rate floor nothing is left to go on with at once: a later pass compares it
        report.finished &= found.finished or found.skipped


async def _read_list(ctx: SyncContext, report: SyncReport, reader: ListReader) -> None:
    """Read what is due on the to-read list of the repositories this pass reads or added to."""
    for repo in sorted(await list_unannounced(ctx) | {repo.lower() for repo in ctx.repos}):
        report.listed.add(await read_repo(reader, repo))


async def _tasks(ctx: SyncContext, report: SyncReport, reader: ListReader, first_asked_at: datetime | None) -> None:
    """Read the project's issues, whole when its first sync is asked for, then act on them."""
    links_whole = False  # a first sync does not read again an issue whose link was hidden
    if first_asked_at is not None:
        done = await read_first(ctx, reader, first_asked_at)
        report.first_synced, report.retry_at, report.listed = done.whole, done.retry_at, done.listed
        report.finished &= done.whole or done.retry_at is not None
    else:
        await _changes(ctx, report)
        await _compare(ctx, report)
        links_whole = await links_reach_all(ctx.session)  # asked before the list is read
        await _read_list(ctx, report, reader)
    report.closed_parents = await close_finished_parents(ctx)
    report.held = await hold_unreadable(ctx, links_whole=links_whole)
    report.held += await hold_untrusted(ctx)


@dataclass(frozen=True)
class _Pass:
    """The project a pass is about, as it was at its start."""

    id: int
    ref: ProjectRef
    active: bool
    first_asked_at: datetime | None  # when its first sync was asked for; None: it is done, or it has none

    @property
    def name(self) -> str:
        return self.ref.name


async def _about(session: AsyncSession, name: str) -> _Pass | None:
    row = await session.scalar(select(Project).where(Project.name == name))
    if row is None:
        return None
    return _Pass(row.id, ref_of(row), not is_onboarding(row), row.first_sync_requested_at)


async def sync_pass(  # noqa: PLR0913 - the pass and what it may reach
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    app: GitHubApp | None,
    deadline: Deadline,
    temporal: TemporalConnection | None = None,
    *,
    project: str,
) -> SyncReport:
    """
    Run one pass over `project` within `deadline`; without `app`, nothing of GitHub but its local schedule files.

    Without `temporal`, its scheduled tasks' Temporal Schedules are left as they are. Of an onboarding project, no task
    is read. The caller holds the project.
    """
    report = SyncReport()
    async with sessions() as session:
        about = await _about(session, project)
        if about is None:  # deleted meanwhile
            return report
        report.project_id = about.id
        if about.active:
            await _schedules(session, settings, about.ref, app)
            if temporal is not None:
                report.schedules = await sync_schedules(session, temporal, project)
        if app is not None:  # None: the GitHub App is not configured, issues are not read
            await _github(session, sessions, app, settings, deadline, about, report)
        await _sweep(session, report, about)
        if app is not None:
            report.branches = await read_stale(session, app, project)
        await session.commit()
        await keep_soon(settings, sessions, [project])
        report.freed = await free_ended(session, about.id)
        await session.commit()
    return report


async def _github(  # noqa: PLR0913, PLR0917 - the pass and what it may reach
    session: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    app: GitHubApp,
    settings: Settings,
    deadline: Deadline,
    about: _Pass,
    report: SyncReport,
) -> None:
    """Read what GitHub has of the project: its issues, its finished runs' pull requests and its people's roles."""
    synced, repos = SyncedRepos(), tuple[str, ...]()
    if about.active:
        synced, repos = await project_repos(session, settings, about.ref, app)
    budgets = Budgets(settings.task_sync.rate_floor)
    ctx = SyncContext(session, app, about.name, about.id, synced, repos, budgets, deadline)
    if about.active:
        reader = ListReader(settings, sessions, app, settings.task_sync.rate_floor, deadline.passed, synced)
        await _tasks(ctx, report, reader, about.first_asked_at)
    report.pull_requests = await read_pull_requests(ctx)
    report.finished &= report.pull_requests.finished
    report.access = await _access(ctx, settings)
    # under the rate floor nothing is left to go on with at once: its next pass reads the rows
    report.finished &= report.access.finished or bool(report.access.rate_floor)


async def _access(ctx: SyncContext, settings: Settings) -> Refreshed:
    """Read again the access rows older than `access.ttl`, the oldest first, until the time box or the rate floor."""
    pairs = await stale_pairs(ctx.session, ctx.project_id, settings.access.ttl, datetime.now(UTC))
    limits = Limits(ctx.deadline.passed, ctx.budgets)
    done = await refresh_pairs(ctx.session, ctx.app, pairs, lambda: datetime.now(UTC), limits)
    if done.rate_floor:
        log.info("task_sync_access_rate_floor", project=ctx.project, pairs=len(done.rate_floor))
    return done


async def _sweep(session: AsyncSession, report: SyncReport, about: _Pass) -> None:
    try:
        report.resolved = await resolve_stale(session, about.id)
        now = datetime.now(UTC)
        report.held_notified = [
            *await notify_held_tasks(session, now, about.name),
            *await notify_due_of(session, now, about.name),
        ]
        report.chats_notified = await notify_open_chats(session, now, about.id)
        await session.commit()
    except DBAPIError as exc:  # a write conflict with a hydrate (the same notification, a deadlock): the next pass
        await _given_up(session, exc)
        log.warning("task_sync_sweep_failed", error=str(exc))
