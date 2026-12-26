"""
Which projects are starved: they have nothing to start (`docs/spec/ui-home.md`, Home's Inbox).

A project is starved when it is active, not paused, and has none of:

- a run going, but one a person is asked something about: it has an open Inbox item that does not only inform, such as a
  gate's or its PRs ready for review;
- a project problem that holds its runs (`fact.api.project_problem_items.holds_runs`), read from the stored problems and
  never computed again: that problem's banner already says why nothing runs;
- a task next up: a ready one nothing of its own holds.

Each is one query over the projects the ones before left, whatever their number. What only warns holds nothing: a red
default branch, a runner's problem while another runner of its pool works, a refused version while the one before runs.
"""

from collections.abc import Collection, Sequence

from fact.api.mirror.reads import offering
from fact.api.project_problem_items import holds_runs
from fact.api.run_counts import ACTIVE
from fact.api.task_facts import run_held
from fact.api.task_groups import startable
from fact.core.enums import INFORMATIONAL_NOTIFICATION_TYPES, ProjectStatus
from fact.core.models import Notification, Project, Run
from fact.core.refusals import FACTORY_REFUSED
from sqlalchemy import and_, exists, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _running(session: AsyncSession, ids: Collection[int]) -> set[int]:
    """Return the projects with a run going that waits on no person."""
    asks = exists().where(
        Notification.run_id == Run.id,
        Notification.resolved_at.is_(None),
        Notification.notification_type.not_in(sorted(INFORMATIONAL_NOTIFICATION_TYPES)),
    )
    query = select(Run.project_id).where(Run.project_id.in_(ids), Run.status.in_(ACTIVE), not_(asks))
    return set(await session.scalars(query.distinct()))


async def _held(session: AsyncSession, names: dict[int, str]) -> set[int]:
    """Return the projects (their names by id) an open problem holds: their own, and a factory refusal naming one."""
    item = Notification
    named = item.refusal["project"].as_string()
    factory = and_(
        item.project_id.is_(None),
        item.dedupe_key.startswith(FACTORY_REFUSED, autoescape=True),
        named.in_(sorted(names.values())),
    )
    query = select(item.project_id, named).where(
        item.resolved_at.is_(None), or_(and_(item.project_id.in_(names), holds_runs()), factory)
    )
    ids = {name: project_id for project_id, name in names.items()}
    return {
        ids[project] if project_id is None else project_id
        for project_id, project in (await session.execute(query)).all()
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
