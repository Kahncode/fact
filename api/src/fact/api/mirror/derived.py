"""
Keep what the mirror computes of its rows (`fact.api.mirror.compute`) in step with a change, in its transaction.

`settle` recomputes the rows a change can move (`fact.api.mirror.affected`), and drops the minimal rows whose last
reference went, unless a run uses them. Every write to the mirror ends with it before its commit: a save of issues read
from GitHub (`fact.api.mirror_writes.save`), and through `refresh` an internal task's, a project's schedule files, a parent the
sync closes, a forgotten issue, a project's deletion. Its cost follows the rows linked to the change, never the size of
the mirror, which keeps every closed task of every project: nothing recomputes the whole of it.
"""

from collections.abc import Iterable

from fact.api.mirror.affected import Reader, waiting_set
from fact.api.mirror.compute import Rows, set_blocking
from fact.api.mirror.links import lowered, named_by_tasks
from fact.api.mirror.store import delete
from fact.core.models import Run
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def refresh(session: AsyncSession, changed: Iterable[str], named: Iterable[str] = ()) -> Rows:
    """
    Settle a change already made in `session` to the rows of `changed` (written, closed, deleted); return the rows read.

    `named`: what those rows named before and after the change (`links.references`), whose last reference may have gone.
    """
    await session.flush()
    keys, others = lowered(changed), lowered(named)
    reader = Reader(session)
    await reader.rows(keys | others)
    await settle(reader, keys, others - keys, keys | others)
    return reader.found


async def settle(reader: Reader, changed: set[str], moved: set[str], loose: set[str]) -> None:
    """
    Recompute what `changed` and `moved` can move (`affected.waiting_set`); only the values that differ are written.

    `loose`: the keys that may have lost their last reference; their minimal rows go unless a full row or a run needs
    them.
    """
    await reader.session.flush()
    await _prune(reader, loose)
    if changed or moved:
        for key in await waiting_set(reader, changed, moved):
            set_blocking(reader.found[key], reader.found)
        await reader.session.flush()


async def _prune(reader: Reader, keys: set[str]) -> None:
    session = reader.session
    minimal = {row.key.lower(): row for row in await reader.rows(keys) if row.minimal}
    if not minimal:
        return
    needed = await named_by_tasks(session, minimal)
    unnamed = {k: row for k, row in minimal.items() if k not in needed}
    if not unnamed:
        return
    ids = [row.id for row in unnamed.values()]
    with_runs = set(await session.scalars(select(Run.task_id).where(Run.task_id.in_(ids)).distinct()))
    for key, row in unnamed.items():
        if row.id not in with_runs:
            await delete(session, row)
            del reader.found[key]
    await session.flush()
