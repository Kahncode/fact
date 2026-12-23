"""
Refresh what the mirror computes of its rows (`fact.api.mirror.compute`): every row, or the ones a change can move.

- `refresh(session)` recomputes every row and drops every minimal row no full row and no run references. The task
  sync's pass runs it once per pass, the net for anything a narrower refresh missed.
- `refresh(session, changed, referenced)` reads only the rows a change to `changed` can move
  (`fact.api.mirror.affected`), recomputes them by the same rules, and drops the minimal rows among those the change
  touched that nothing references any more. Every write to the mirror outside the task sync's pass (a webhook, a
  hydrate, an internal task, one project's schedule files, a forget, a project's deletion) runs it, so its cost follows
  the rows linked to the change, never the size of the mirror, which keeps every closed task of every project.

Both write only the values that moved.
"""

from collections.abc import Iterable

from fact.api.mirror.affected import Reader, chunks, lists_any, lowered, reachable, waiters, waiting_set
from fact.api.mirror.compute import Rows, computed_waiting_on, effective_priorities, load, recompute
from fact.api.mirror.store import delete
from fact.core.models import Run
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def refresh(session: AsyncSession, changed: Iterable[str] | None = None, referenced: Iterable[str] = ()) -> Rows:
    """
    Recompute the rows a change can move and drop the minimal rows it left unreferenced; return the rows read.

    `changed`: the keys of the rows that changed (written, closed, deleted); None recomputes every row. `referenced`:
    what those rows named before and after the change (`affected.references`), whose state the change may have
    written too. The rows returned are those read: every one the change can move, with what its rules read.
    """
    await session.flush()
    if changed is None:
        return await _every(session)
    keys = lowered(changed)
    return await _some(session, keys, lowered(referenced) - keys)


def _referenced(rows: Rows) -> set[str]:
    found: set[str] = set()
    for row in rows.values():
        if not row.minimal:
            found |= lowered([*row.sub_issues, *row.blockers, *row.depends_on, row.parent])
    return found


async def _every(session: AsyncSession) -> Rows:
    rows = await load(session)
    referenced = _referenced(rows)
    with_runs = set(await session.scalars(select(Run.task_id).where(Run.task_id.is_not(None)).distinct()))
    for key, row in list(rows.items()):
        if row.minimal and key not in referenced and row.id not in with_runs:
            await delete(session, row)
            del rows[key]
    recompute(rows)
    await session.flush()
    return rows


async def _some(session: AsyncSession, changed: set[str], referenced: set[str]) -> Rows:
    reader = Reader(session)
    await reader.rows(changed | referenced)
    await _prune(reader, changed | referenced)
    waiting = await waiting_set(reader, changed, referenced)
    rows = reader.found
    before = {k: list(rows[k].waiting_on or []) for k in waiting}
    for key in waiting:
        if rows[key].waiting_on != (value := computed_waiting_on(rows[key], rows)):
            rows[key].waiting_on = value
    await session.flush()  # the reverse lookups of `waiters` read what each row waits on now
    reached = await reachable(reader, changed | referenced | waiting, before)
    scope = reached | await waiters(reader, reached)
    _prioritize({k: rows[k] for k in scope if k in rows}, reached)
    await session.flush()
    return rows


def _prioritize(scope: Rows, keys: set[str]) -> None:
    """Set the `effective_priority` of the full rows of `keys`, computed over `scope`: every row their waiters reach."""
    full = [r for r in scope.values() if not r.minimal]
    effective = effective_priorities(full, {r.key.lower(): list(r.waiting_on or []) for r in full}, scope)
    for key in keys:
        row = scope.get(key)
        if row is not None and not row.minimal and row.effective_priority != effective[key]:
            row.effective_priority = effective[key]


async def _prune(reader: Reader, keys: set[str]) -> None:
    """Delete the minimal rows of `keys` no full row references and no run does."""
    minimal = {k: r for k in keys if (r := reader.found.get(k)) is not None and r.minimal}
    if not minimal:
        return
    session, referenced = reader.session, set[str]()
    lists = [MirroredTask.sub_issues, MirroredTask.blockers, MirroredTask.depends_on]
    for chunk in chunks(minimal):
        named = or_(func.lower(MirroredTask.parent).in_(chunk), *(lists_any(c, chunk) for c in lists))
        query = select(MirroredTask.parent, *lists).where(MirroredTask.minimal.is_(False), named)
        for parent, subs, blockers, depends_on in await session.execute(query):
            referenced |= lowered([parent, *subs, *blockers, *depends_on])
    loose = {k: r for k, r in minimal.items() if k not in referenced}
    ids = [r.id for r in loose.values()]
    with_runs = set(await session.scalars(select(Run.task_id).where(Run.task_id.in_(ids)).distinct())) if ids else set()
    for key, row in loose.items():
        if row.id not in with_runs:
            await delete(session, row)
            del reader.found[key]
    await session.flush()
