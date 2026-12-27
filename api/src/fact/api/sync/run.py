"""
One sync pass: the schedules, the changes, the comparison, the to-read list, the actions, the pull requests.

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

A quiet project (`fact.api.quiet`) is skipped: its schedules, issues, access rows and checks are not read and its
Inbox items stay as they are. A task repository it shares with another project is still read, and so is an issue of its
that another project's task waits on. With `only`, the pass is about that one project, quiet or not: its catch-up
(`fact.api.sync.catch_up`). The full pass of the sync service is `fact.api.sync.full_pass.sync_and_start`.

The changes phase (`fact.api.sync.changes`) and what no event tells (`fact.api.sync.unannounced`) only add to the
to-read list; the comparison, once a day per repository (`fact.api.sync.compare`), saves the open tasks that differ and
adds those GitHub did not list. The pass then reads what is due on the list (`fact.api.sync.read_list`), so the actions see the
mirror current. No closed task is read on a schedule. Before each task repository whose changes or open tasks it lists,
the pass asks `claim` (the service's: not the repository a project's first sync reads, `fact.api.sync.first_sync_run`).

Each save writes what differs with what it moves on other tasks, in one transaction (`fact.api.mirror.save`): the pass
reads what is due and what changed, never the whole mirror. The time box is checked between pages and batches, so
a pass may overrun it by one request; what it did not reach, the next pass goes on with (the saved cursors, the list; the
repository compared the longest ago first). Each step's failure is logged and the pass goes on with the next one.

A write conflict with another writer of the mirror (the webhook, a hydrate: the same new row, or a Postgres deadlock,
`fact.api.mirror.conflicts`) never ends the pass: a phase or an action that meets one is rolled back and left for the
next pass. Any other database error is raised.
"""

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
from fact.api.branch_checks import read_stale
from fact.api.chat_open_notifications import notify_open_chats
from fact.api.held_notifications import notify_held_tasks
from fact.api.human_tasks import notify_due
from fact.api.mirror.conflicts import committed, is_conflict
from fact.api.mirror.repos import links_reach_all, synced_repos
from fact.api.mirror.to_read import due_repos
from fact.api.notification_sweep import resolve_stale
from fact.api.project_access import Limits, Refreshed, refresh_pairs, stale_pairs
from fact.api.project_problem_inbox import keep_all
from fact.api.projects import registry
from fact.api.quiet import quiet_projects
from fact.api.schedule_firing import ScheduleSync, sync_schedules
from fact.api.slots import free_ended
from fact.api.sync.actions import close_finished_parents, hold_unreadable, hold_untrusted
from fact.api.sync.budget import Budgets, Claim, Deadline, SyncContext
from fact.api.sync.changes import Changes, read_changes
from fact.api.sync.compare import Compared, compare_repo
from fact.api.sync.pull_requests import PullRequests, read_pull_requests
from fact.api.sync.read_list import ListRead, ListReader, read_repo
from fact.api.sync.schedules import read_schedules_into_mirror
from fact.api.sync.unannounced import list_unannounced
from fact.api.temporal import TemporalConnection
from fact.api.webhooks.deliveries import prune_deliveries
from fact.core.github import GitHubError
from fact.core.github.app import GitHubApp
from fact.core.logging import get_logger
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import TaskCursor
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
    pruned_deliveries: int = 0  # webhook deliveries older than their retention, deleted
    schedules: ScheduleSync | None = None  # what the pass changed in Temporal's Schedules; None: not reached
    finished: bool = True  # False: the time box cut it
    reconciled: list[str] = field(default_factory=list)  # workflow ids of open runs recorded ended from Temporal
    orphans: list[str] = field(default_factory=list)  # open workflows with no run row, terminated
    drifted: list[str] = field(default_factory=list)  # projects whose benchmark `drift` cron started a fill
    started: list[str] = field(default_factory=list)  # workflow ids `start_next` started once the pass was done
    access: Refreshed | None = None  # the access rows past their ttl read again; None: not reached
    activated: list[str] = field(default_factory=list)  # onboarding projects whose `.fact/` is now valid
    analyses: list[str] = field(default_factory=list)  # run ids of the experiments' analyses started
    files_deleted: list[str] = field(default_factory=list)  # ended runs whose old files the pass deleted
    branches: list[str] = field(default_factory=list)  # repositories whose default branch checks were read again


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
    for repo, _ in ctx.synced.github.values():
        if repo.lower() in ctx.synced.asleep:
            continue
        if ctx.deadline.passed():
            report.finished = False
            return
        if not await ctx.claim(repo):  # its first sync reads it
            continue
        try:
            found = await read_changes(ctx, repo)
        except (GitHubError, httpx.HTTPError, DBAPIError) as exc:  # a write conflict: the next pass reads it again
            await _given_up(ctx.session, exc)
            log.warning("task_sync_changes_failed", repo=repo, error=str(exc))
            continue
        report.changes.append(found)
        report.finished &= found.finished


async def _by_last_comparison(ctx: SyncContext) -> list[str]:
    """Return the task repositories the pass reads, the one compared the longest ago first."""
    compared = dict((await ctx.session.execute(select(TaskCursor.repo, TaskCursor.compared_at))).all())
    await ctx.session.commit()  # no transaction is open while GitHub answers
    repos = [repo for repo, _ in ctx.synced.github.values() if repo.lower() not in ctx.synced.asleep]
    never = datetime.min.replace(tzinfo=UTC)
    return sorted(repos, key=lambda repo: compared.get(repo) or never)


async def _compare(ctx: SyncContext, report: SyncReport) -> None:
    for repo in await _by_last_comparison(ctx):
        if ctx.deadline.passed():
            report.finished = False
            return
        if not await ctx.claim(repo):  # its first sync reads it
            continue
        try:
            found = await compare_repo(ctx, repo)
        except (GitHubError, httpx.HTTPError, DBAPIError) as exc:  # the next pass goes on from its page
            await _given_up(ctx.session, exc)
            log.warning("task_sync_compare_failed", repo=repo, error=str(exc))
            continue
        report.compared.append(found)
        report.finished &= found.finished


async def _read_list(ctx: SyncContext, report: SyncReport, reader: ListReader, *, all_due: bool) -> None:
    """Read what is due on the to-read list; without `all_due`, only of the repositories this pass reads or added to."""
    mine = await list_unannounced(ctx.session, ctx.synced) | (ctx.synced.github.keys() - ctx.synced.asleep)
    repos = await due_repos(ctx.session, datetime.now(UTC))
    await ctx.session.commit()
    for repo in repos:
        if all_due or repo in mine:
            report.listed.add(await read_repo(reader, repo))


async def _github(
    ctx: SyncContext, report: SyncReport, reader: ListReader, skip: Collection[str], only: str | None
) -> None:
    await _changes(ctx, report)
    await _compare(ctx, report)
    await ctx.claim("")  # no repository is listed past here
    # asked before the list is read; a pass about one project does not know every repository the others sync
    links_whole = only is None and await links_reach_all(ctx.session, ctx.synced)
    await _read_list(ctx, report, reader, all_due=only is None)
    report.closed_parents = await close_finished_parents(ctx.session, ctx.app, ctx.synced)
    report.held = await hold_unreadable(ctx.session, ctx.app, ctx.synced, links_whole=links_whole)
    report.held += await hold_untrusted(ctx.session, ctx.app, ctx.synced)
    report.pull_requests = await read_pull_requests(ctx, skip)
    report.finished &= report.pull_requests.finished


async def sync_pass(  # noqa: PLR0913 - the pass and what it may reach
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    app: GitHubApp | None,
    deadline: Deadline,
    temporal: TemporalConnection | None = None,
    *,
    claim: Claim | None = None,
    only: str | None = None,
) -> SyncReport:
    """
    Run one pass within `deadline`; without `app`, only the local schedule files.

    Without `temporal`, the scheduled tasks' Temporal Schedules are left as they are. `claim` is asked before each
    task repository is read (the service's: not the one a first sync reads; `""`: none any more). `only`: the
    one project it is about; None: every project that is not quiet.
    """
    report = SyncReport()
    refs = await registry(sessions)
    async with sessions() as session:
        if only is None:
            skip = await quiet_projects(session)
        else:
            skip = frozenset(ref.name for ref in refs if ref.name != only)
        synced = await synced_repos(session, settings, refs, app, skip)
        for ref in [ref for ref in refs if ref.name not in skip]:
            await _schedules(session, settings, ref, app)
        if temporal is not None:
            report.schedules = await sync_schedules(session, temporal, skip=skip)
        if app is not None:  # None: the GitHub App is not configured, issues are not read
            budgets = Budgets(settings.task_sync.rate_floor)
            ctx = SyncContext(session, app, synced, budgets, deadline, **({"claim": claim} if claim else {}))
            reader = ListReader(settings, sessions, app, settings.task_sync.rate_floor, deadline.passed)
            await _github(ctx, report, reader, skip, only)
            report.access = await _access(session, app, settings, ctx, skip)
            report.finished &= report.access.finished
        await _sweep(session, report, skip)
        if app is not None:
            report.branches = await read_stale(session, app, skip)
        await keep_all(settings, session, skip)
        report.freed = await free_ended(session)
        await session.commit()
    return report


async def _access(
    session: AsyncSession, app: GitHubApp, settings: Settings, ctx: SyncContext, skip: Collection[str]
) -> Refreshed:
    """Read again the access rows older than `access.ttl`, the oldest first, until the time box or the rate floor."""
    pairs = await stale_pairs(session, settings.access.ttl, datetime.now(UTC), skip)
    limits = Limits(ctx.deadline.passed, ctx.budgets)
    done = await refresh_pairs(session, app, pairs, lambda: datetime.now(UTC), limits)
    if done.rate_floor:
        log.info("task_sync_access_rate_floor", pairs=len(done.rate_floor))
    return done


async def _sweep(session: AsyncSession, report: SyncReport, skip: Collection[str]) -> None:
    try:
        report.resolved = await resolve_stale(session, skip)
        now = datetime.now(UTC)
        report.held_notified = [
            *await notify_held_tasks(session, now, skip),
            *await notify_due(session, now, skip=skip),
        ]
        report.chats_notified = await notify_open_chats(session, now, skip)
        report.pruned_deliveries = await prune_deliveries(session, now)
        await session.commit()
    except DBAPIError as exc:  # a write conflict with a hydrate (the same notification, a deadlock): the next pass
        await _given_up(session, exc)
        log.warning("task_sync_sweep_failed", error=str(exc))
