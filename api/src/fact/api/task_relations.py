"""The other tasks a row of the Tasks page names: what it waits on, what waits on it, each with the state it shows."""

from collections import defaultdict
from collections.abc import Collection, Sequence

from fact.api.mirror.affected import lists_any
from fact.api.task_facts import ProjectFacts
from fact.api.task_groups import shown_state
from fact.api.task_queue import MirroredView
from fact.api.task_schemas import RelatedTask, TaskOut
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def _blocks(session: AsyncSession, project: str, keys: Collection[str]) -> dict[str, list[str]]:
    """Return, for each of `keys`, the project's open tasks that wait on it: as a dependency, or as what gates them."""
    if not keys:
        return {}
    wanted = {key.lower() for key in keys}
    row = MirroredTask
    names = or_(
        func.lower(row.gated_by).in_(sorted(wanted)), *(lists_any(c, wanted) for c in (row.waiting_on, row.depends_on))
    )
    query = (
        select(row.key, row.gated_by, row.waiting_on, row.depends_on)
        .where(row.project == project, row.minimal.is_(False), row.state == "open", names)
        .order_by(func.length(row.key), row.key)
    )
    found: dict[str, list[str]] = defaultdict(list)
    for key, gated_by, waiting_on, depends_on in await session.execute(query):
        named = {k.lower() for k in [gated_by, *(waiting_on or []), *(depends_on or [])] if k}
        for each in named & wanted:
            found[each].append(key)
    return found


async def _shown(session: AsyncSession, keys: Collection[str], facts: ProjectFacts) -> dict[str, RelatedTask]:
    if not keys:
        return {}
    query = select(MirroredTask.key, shown_state(facts)).where(
        func.lower(MirroredTask.key).in_(sorted(keys)), MirroredTask.minimal.is_(False)
    )
    return {key.lower(): RelatedTask(key=key, shown_state=state) for key, state in await session.execute(query)}


async def related(
    session: AsyncSession,
    project: str,
    views: Sequence[MirroredView],
    facts: ProjectFacts,
    *,
    blocking: Collection[str],
) -> list[TaskOut]:
    """Return the views as tasks with their relations; what waits on a task is read for those of `blocking` alone."""
    blocks = await _blocks(session, project, blocking)
    named = {v.key.lower(): [*v.blocked_by, *blocks.get(v.key.lower(), [])] for v in views}
    shown = await _shown(session, {k.lower() for keys in named.values() for k in keys}, facts)
    return [
        TaskOut.mirrored(view).model_copy(
            update={
                "blocks": blocks.get(view.key.lower(), []),
                "related": [shown[k.lower()] for k in named[view.key.lower()] if k.lower() in shown],
            }
        )
        for view in views
    ]
