"""
One sync pass: the schedules, the changes, crawl and hydrate phases, the actions, the pull requests.

Each active project's `.fact/schedules/` is read whole (`fact.api.sync.schedules`), and Temporal's
Schedules are brought in step with the rows it leaves (`fact.api.schedule_firing`), given a Temporal connection.

The pull requests phase reads the open change sets of finished runs again (`fact.api.sync.pull_requests`). The access
phase reads again from GitHub every `project_access` row older than `access.ttl`, the oldest first, within the time
box and skipping homes whose installation is under `task_sync.rate_floor` (`fact.api.project_access`), so a lost
collaborator or team delivery is corrected. The pass
ends with the notification sweep: it resolves what no longer applies (`fact.api.notification_sweep.resolve_stale`) and
adds the `task_held` of every held task without one (`fact.api.held_notifications.notify_held_tasks`; a human task once due, `fact.api.human_tasks.notify_due`)
and the `chat_open` of each forgotten chat holding a ready task (`fact.api.chat_open_notifications`), reads again the
default branch checks of every repository whose record is older than its head or than a few minutes
(`fact.api.branch_checks.read_stale`, with the App), keeps each project's Inbox items of its problems
(`fact.api.project_problem_inbox.keep_all`: no runner, a pool or the project paused, a default branch red),
frees the
slot (or the request for one) of every run that ended still holding it (`fact.api.slots.free_ended`), and prunes
the old webhook deliveries (`fact.api.webhooks.deliveries`).

`sync_and_start` is the full pass the sync service runs on its interval (`fact.api.sync.service`): the pass, then every onboarding project whose home holds a
valid `.fact/` goes live (`fact.api.onboarding_activation`), then the end of every open run whose Temporal
workflow already closed or is gone (`fact.api.sync.closed_runs`, a lost run's restart in `fact.api.sync.lost_runs`),
then the termination of every open workflow no run row holds (`fact.api.sync.orphans`), then the analyses of the
experiments whose `analyze` cron fired (`fact.api.analyses.start_due_analyses`), then `start_next` for every pool (`start_all`), so a slot that
frees is used in the same pass: the safety net for anything time-based (a usage window's reset) and for whatever the pass found ready.

Before each task repository it reads, the pass asks `claim` (the service's: not the repository a project's first sync
reads, `fact.api.sync.first_sync_run`), and once the GitHub phases are done it clears the first sync request of each
project it read whole (`fact.api.sync.first_sync.clear_read`).

The mirror is recomputed whole (`derived.refresh`) after each phase: the net for anything a narrow refresh missed. The time box is checked between pages and batches, so
a pass may overrun it by one request; what it did not reach, the next pass reads first (the saved cursor, the oldest
rows). Each step's failure is logged and the pass goes on with the next one.

A write conflict with another writer of the mirror (the webhook, a hydrate: the same new row, or a Postgres deadlock,
`fact.api.mirror.conflicts`) never ends the pass: a phase that meets one is rolled back and left for the next pass,
and each `refresh` is tried again a bounded number of times, then left too (its actions then act on no rows). Any
other database error is raised.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from fact.api.analyses import start_due_analyses
from fact.api.benchmark_triggers import drift_due
from fact.api.branch_checks import read_stale
from fact.api.chat_open_notifications import notify_open_chats
from fact.api.held_notifications import notify_held_tasks
from fact.api.human_tasks import notify_due
from fact.api.mirror.compute import Rows
from fact.api.mirror.conflicts import committed, is_conflict
from fact.api.mirror.derived import refresh
from fact.api.mirror.repos import synced_repos
from fact.api.notification_sweep import resolve_stale
from fact.api.onboarding_activation import activate_waiting
from fact.api.project_access import Limits, Refreshed, refresh_pairs, stale_pairs
from fact.api.project_problem_inbox import keep_all
from fact.api.projects import registry
from fact.api.schedule_firing import ScheduleSync, sync_schedules
from fact.api.scheduler import start_all
from fact.api.slots import free_ended
from fact.api.sync.actions import close_finished_parents, hold_unreadable, hold_untrusted
from fact.api.sync.budget import Budgets, Claim, Deadline, SyncContext
from fact.api.sync.changes import Changes, read_changes
from fact.api.sync.closed_runs import record_closed_runs
from fact.api.sync.crawl import Crawled, crawl_repo
from fact.api.sync.first_sync import clear_read
from fact.api.sync.hydrate import Hydrated, hydrate_due
from fact.api.sync.orphans import terminate_orphans
from fact.api.sync.pull_requests import PullRequests, read_pull_requests
from fact.api.sync.schedules import read_schedules_into_mirror
from fact.api.temporal import TemporalConnection
from fact.api.webhooks.deliveries import prune_deliveries
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.settings import Settings
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import State

log = get_logger(__name__)


@dataclass
class SyncReport:
    changes: list[Changes] = field(default_factory=list)
    crawled: list[Crawled] = field(default_factory=list)
    hydrated: Hydrated | None = None
    closed_parents: list[str] = field(default_factory=list)
    held: list[str] = field(default_factory=list)
    pull_requests: PullRequests | None = None
    resolved: int = 0  # notifications the sweep resolved
    held_notified: list[str] = field(default_factory=list)  # tasks held without a notification that got one
    chats_notified: list[str] = field(default_factory=list)  # tasks whose forgotten chat got its `chat_open`
    freed: list[str] = field(default_factory=list)  # ended runs whose slot the pass freed
    pruned_deliveries: int = 0  # webhook deliveries older than their retention, deleted
    schedules: ScheduleSync | None = None  # what the pass changed in Temporal's Schedules; None: not reached
    finished: bool = True  # False: the time box cut it
    reconciled: list[str] = field(default_factory=list)  # workflow ids of open runs recorded ended from Temporal
    orphans: list[str] = field(default_factory=list)  # open workflows with no run row, terminated
    drifted: list[str] = field(default_factory=list)  # projects whose benchmark `drift` cron started a fill
    started: list[str] = field(default_factory=list)  # workflow ids `start_next` started once the pass was done
    access: Refreshed | None = None  # the access rows past their ttl read again; None: not reached
    activated: list[str] = field(default_factory=list)  # onboarding projects whose `.fact/` is now valid
    analyses: list[str] = field(default_factory=list)  # run ids of the experiments' analyses their cron started
    branches: list[str] = field(default_factory=list)  # repositories whose default branch checks were read again
    first_synced: list[str] = field(default_factory=list)  # projects whose first sync request it cleared, read whole


async def _given_up(session: AsyncSession, exc: Exception) -> None:
    """Roll back a step that failed on GitHub or on a write conflict; any other database error is raised."""
    await session.rollback()
    if isinstance(exc, DBAPIError) and not is_conflict(exc):
        raise exc


async def refresh_mirror(session: AsyncSession) -> Rows:
    """Recompute the mirror and commit; one that keeps conflicting is logged, and the pass goes on with no rows."""
    try:
        return await committed(session, lambda: refresh(session))
    except DBAPIError as exc:
        if not is_conflict(exc):
            raise
        log.warning("task_sync_refresh_conflict", error=str(exc))
        return {}


async def _changes(ctx: SyncContext, report: SyncReport) -> None:
    for repo, project in ctx.synced.github.values():
        if ctx.deadline.passed():
            report.finished = False
            return
        if not await ctx.claim(repo):  # its first sync reads it
            continue
        try:
            found = await read_changes(ctx, repo, project)
        except (GitHubError, httpx.HTTPError, DBAPIError) as exc:  # a write conflict: the next pass reads it again
            await _given_up(ctx.session, exc)
            log.warning("task_sync_changes_failed", repo=repo, error=str(exc))
            continue
        report.changes.append(found)
        report.finished &= found.finished


async def _crawl(ctx: SyncContext, report: SyncReport, settings: Settings) -> None:
    interval = timedelta(seconds=settings.task_sync.crawl_interval_seconds)
    for repo, project in ctx.synced.github.values():
        if not await ctx.claim(repo):
            continue
        try:
            report.crawled.append(
                await crawl_repo(ctx, repo, project, interval, settings.task_sync.crawl_pages_per_pass)
            )
        except (GitHubError, httpx.HTTPError, DBAPIError) as exc:  # the next pass goes on from its page
            await _given_up(ctx.session, exc)
            log.warning("task_sync_crawl_failed", repo=repo, error=str(exc))


async def _github(ctx: SyncContext, report: SyncReport, settings: Settings) -> None:
    max_age = timedelta(seconds=settings.task_sync.hydrate_max_age_seconds)
    closed_max_age = timedelta(seconds=settings.task_sync.hydrate_closed_max_age_seconds)
    await _changes(ctx, report)
    await _crawl(ctx, report, settings)
    await refresh_mirror(ctx.session)
    try:
        report.hydrated = await hydrate_due(ctx, max_age, closed_max_age)
        report.finished &= report.hydrated.finished
    except (GitHubError, httpx.HTTPError) as exc:
        await ctx.session.rollback()
        log.warning("task_sync_hydrate_failed", error=str(exc))
    rows = await refresh_mirror(ctx.session)  # committed: the actions wait on GitHub, never with the write lock held
    report.closed_parents = await close_finished_parents(ctx.session, ctx.app, rows)
    report.held = await hold_unreadable(ctx.session, ctx.app, rows, ctx.synced)
    report.held += await hold_untrusted(ctx.session, ctx.app, rows)
    await ctx.claim("")  # no repository is read past here
    crawl_on = settings.task_sync.crawl_pages_per_pass > 0
    report.first_synced = await clear_read(
        ctx.session, ctx.synced, report.changes, report.crawled, report.hydrated, crawl_on=crawl_on
    )
    report.pull_requests = await read_pull_requests(ctx)
    report.finished &= report.pull_requests.finished


async def sync_pass(  # noqa: PLR0913 - the pass and what it may reach
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    app: GitHubApp | None,
    deadline: Deadline,
    temporal: TemporalConnection | None = None,
    *,
    claim: Claim | None = None,
) -> SyncReport:
    """
    Run one pass within `deadline`; without `app`, only the local schedule files.

    Without `temporal`, the scheduled tasks' Temporal Schedules are left as they are. `claim` is asked before each
    task repository is read (the service's: not the one a first sync reads; `""`: none any more).
    """
    report = SyncReport()
    refs = await registry(sessions)
    async with sessions() as session:
        synced = await synced_repos(session, settings, refs, app)
        for ref in refs:
            await read_schedules_into_mirror(session, settings, ref, app)
        await session.commit()
        if temporal is not None:
            report.schedules = await sync_schedules(session, temporal)
        if app is not None:  # None: the GitHub App is not configured, issues are not read
            budgets = Budgets(settings.task_sync.rate_floor)
            ctx = SyncContext(session, app, synced, budgets, deadline, **({"claim": claim} if claim else {}))
            await _github(ctx, report, settings)
            report.access = await _access(session, app, settings, ctx)
            report.finished &= report.access.finished
        await refresh_mirror(session)
        await _sweep(session, report)
        if app is not None:
            report.branches = await read_stale(session, app)
        await keep_all(settings, session)
        report.freed = await free_ended(session)
        await session.commit()
    return report


async def _access(session: AsyncSession, app: GitHubApp, settings: Settings, ctx: SyncContext) -> Refreshed:
    """Read again the access rows older than `access.ttl`, the oldest first, until the time box or the rate floor."""
    pairs = await stale_pairs(session, settings.access.ttl, datetime.now(UTC))
    limits = Limits(ctx.deadline.passed, ctx.budgets)
    done = await refresh_pairs(session, app, pairs, lambda: datetime.now(UTC), limits)
    if done.rate_floor:
        log.info("task_sync_access_rate_floor", pairs=len(done.rate_floor))
    return done


async def _sweep(session: AsyncSession, report: SyncReport) -> None:
    try:
        report.resolved = await resolve_stale(session)
        now = datetime.now(UTC)
        report.held_notified = [*await notify_held_tasks(session, now), *await notify_due(session, now)]
        report.chats_notified = await notify_open_chats(session, now)
        report.pruned_deliveries = await prune_deliveries(session, now)
        await session.commit()
    except DBAPIError as exc:  # a write conflict with a hydrate (the same notification, a deadlock): the next pass
        await _given_up(session, exc)
        log.warning("task_sync_sweep_failed", error=str(exc))


async def sync_and_start(
    state: State, app: GitHubApp | None, deadline: Deadline, claim: Claim | None = None
) -> SyncReport:
    """
    Run one pass, reconcile the runs with Temporal both ways, then `start_next` for every pool.

    Before the starts, a project whose benchmark `drift` cron fired gets its drift fill (`benchmark_triggers`).
    `state` carries what a start needs (as `app.state` does).
    """
    report = await sync_pass(state.settings, state.sessions, app, deadline, state.temporal, claim=claim)
    if app is not None:
        report.activated = await activate_waiting(state)
    report.reconciled = await record_closed_runs(state)
    report.orphans = await terminate_orphans(state, datetime.now(UTC))
    report.drifted = await drift_due(state, datetime.now(UTC))
    report.analyses = await start_due_analyses(state)
    report.started = [run.workflow_id for result in await start_all(state) for run in result.started]
    return report
