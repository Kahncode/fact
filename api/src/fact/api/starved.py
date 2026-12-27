"""
Which projects are starved: they have nothing to start (`docs/spec/ui-home.md`, Home's Inbox).

A project is starved when it is active, not paused, and has none of:

- a run going, but one a person is asked something about: it has an open Inbox item that does not only inform, such as a
  gate's or its PRs ready for review;
- a project problem that holds its runs, read from its open Inbox items (`fact.api.project_problem_inbox`, the
  workers' refusals) and never computed again: that problem's banner and item already say why nothing runs;
- a task next up: a ready one nothing of its own holds.

Each is one query over the projects the ones before left, whatever their number. What only warns holds nothing: a red
default branch, a runner's problem while another runner of the project works. A `runner_problem` item is stored with one
severity whatever its project's other runners do, so the runners' heartbeats say which it is.
"""

from collections import defaultdict
from collections.abc import Collection, Sequence
from datetime import UTC, datetime

from fact.api.capacity import connected_of
from fact.api.mirror.reads import offering
from fact.api.project_problems import CONFIG_UNREADABLE
from fact.api.task_facts import run_held
from fact.api.task_groups import startable
from fact.core.enums import (
    INFORMATIONAL_NOTIFICATION_TYPES,
    OPEN_RUN_STATUSES,
    NotificationSeverity,
    NotificationType,
    ProjectStatus,
)
from fact.core.models import Notification, Project, Run
from fact.core.refusals import FACTORY_REFUSED, MACHINE_REFUSED, VERSION_REFUSED
from sqlalchemy import and_, exists, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

# the problems that hold a project's runs for as long as their item is open
_HOLDING = (
    NotificationType.NO_RUNNER,
    NotificationType.POOL_PAUSED,
    NotificationType.BUDGET_REACHED,
    NotificationType.PROJECT_PAUSED,
)


async def _running(session: AsyncSession, ids: Collection[int]) -> set[int]:
    """Return the projects with a run going that waits on no person."""
    asks = exists().where(
        Notification.run_id == Run.id,
        Notification.resolved_at.is_(None),
        Notification.notification_type.not_in(sorted(INFORMATIONAL_NOTIFICATION_TYPES)),
    )
    query = select(Run.project_id).where(Run.project_id.in_(ids), Run.status.in_(OPEN_RUN_STATUSES), not_(asks))
    return set(await session.scalars(query.distinct()))


async def _held(session: AsyncSession, names: dict[int, str]) -> set[int]:
    """Return the projects (their names by id) an open problem holds: their own items, and a factory refusal naming one."""
    item = Notification
    refused = or_(*(item.dedupe_key.startswith(p, autoescape=True) for p in (VERSION_REFUSED, CONFIG_UNREADABLE)))
    config = and_(
        item.notification_type == NotificationType.ERROR, item.severity == NotificationSeverity.ERROR, refused
    )
    holding = item.notification_type.in_([*_HOLDING, NotificationType.RUNNER_PROBLEM])
    named = item.refusal["project"].as_string()
    factory = and_(
        item.project_id.is_(None),
        item.dedupe_key.startswith(FACTORY_REFUSED, autoescape=True),
        named.in_(sorted(names.values())),
    )
    query = select(item.project_id, named, item.notification_type, item.dedupe_key).where(
        item.resolved_at.is_(None), or_(and_(item.project_id.in_(names), or_(holding, config)), factory)
    )
    ids = {name: project_id for project_id, name in names.items()}
    found: set[int] = set()
    refusing: dict[int, set[str]] = defaultdict(set)  # each project's machines with a problem
    for project_id, project, notification_type, key in (await session.execute(query)).all():
        if notification_type == NotificationType.RUNNER_PROBLEM:
            refusing[project_id].add(key.removeprefix(MACHINE_REFUSED).split(":")[1])
        else:
            found.add(ids[project] if project_id is None else project_id)
    return found | await _without_runner(session, names, refusing)


async def _without_runner(session: AsyncSession, names: dict[int, str], refusing: dict[int, set[str]]) -> set[int]:
    """Return the projects of `refusing` with no connected runner that works, their machines with a problem aside."""
    if not refusing:
        return set()
    runners = await connected_of(session, datetime.now(UTC), {names[project_id] for project_id in refusing})
    return {
        project_id
        for project_id, machines in refusing.items()
        if all(r.hold or r.machine_id in machines for r in runners.get(names[project_id], []))
    }


async def starved(session: AsyncSession, projects: Sequence[Project], max_failed: int) -> set[int]:
    """Return the ids of those of `projects` that are starved."""
    left = {p.id: p.name for p in projects if p.status == ProjectStatus.ACTIVE and not p.paused}
    for excluded in (_running, _held):
        if not left:
            return set()
        out = await excluded(session, left)
        left = {project_id: name for project_id, name in left.items() if project_id not in out}
    if not left:
        return set()
    capped, chats = await run_held(session, max_failed, left.values())
    busy = await offering(session, left.values(), startable(capped, chats))
    return {project_id for project_id, name in left.items() if name not in busy}
