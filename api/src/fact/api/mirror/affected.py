"""
The rows a change to some tasks can move, and what recomputing them reads: what `derived.settle` works on.

A change is given as two sets of keys: the rows that *changed* (any field the rules read: a new, closed or deleted task,
its labels, its links), and those of which only the state may have (*moved*: an issue read through one that names it). By
the rules of `fact.api.mirror.compute`, what blocks a task (`waiting_on`, `gated_by`, the `waits_on_*`) moves for a
changed row and every descendant (a task inherits its ancestors' blockers and `Depends on`), and for the waiters of
either: the rows naming it as a blocker or in `Depends on` with their descendants, and the rows naming it as a
sub-issue. Its context is each of those rows' ancestors and what they and their ancestors name.

Each of those is a lookup by an index (`fact.api.mirror.links`), and every row read is locked until the commit: of two
writers changing linked tasks, the second waits and computes from what the first left, so what blocks a task is never
computed from a state another transaction is changing.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from fact.api.mirror.compute import Rows, seen
from fact.api.mirror.links import MAX_ANCESTORS, descendants, load_links, lowered, namers
from fact.core.task_mirror_models import MirroredTask, TaskLinkType
from sqlalchemy import false, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class Reader:
    """The rows read for one save, locked, by lower-cased key; a key is asked for once, found or not."""

    session: AsyncSession
    found: Rows = field(default_factory=dict)
    asked: set[str] = field(default_factory=set)
    before: dict[str, tuple[object, ...] | None] = field(default_factory=dict)  # `compute.seen` of each as read
    bodiless: set[str] = field(default_factory=set)  # those whose body is null: known without reading any body

    def keep(self, row: MirroredTask) -> None:
        """Take in a row this save adds."""
        self.found[row.key.lower()] = row
        self.before[row.key.lower()] = None
        self.asked.add(row.key.lower())

    async def rows(self, keys: Iterable[str | None]) -> list[MirroredTask]:
        """Return the rows of `keys` the mirror has, read now, as the database has them, unless asked for before."""
        wanted = lowered(keys)
        if missing := wanted - self.asked:
            if not self.asked:
                await self._take_turn()
            self.asked |= missing
            query = (
                select(MirroredTask, MirroredTask.body.is_(None))
                .where(func.lower(MirroredTask.key).in_(sorted(missing)))
                .order_by(MirroredTask.key)  # one order for every writer: two of them seldom deadlock
                .with_for_update(key_share=True)  # a run may still point at the row meanwhile
                .execution_options(populate_existing=True)
            )
            for row, bodiless in await self.session.execute(query):
                self.found[row.key.lower()] = row
                self.before[row.key.lower()] = seen(row)
                if bodiless:
                    self.bodiless.add(row.key.lower())
        return [self.found[k] for k in sorted(wanted) if k in self.found]

    def woken(self) -> set[str]:
        """Return the projects where something `start_next` reads of a task changed since the rows were read."""
        states = ((was, seen(self.found.get(key))) for key, was in self.before.items())
        projects = {state[0] for was, now in states if was != now for state in (was, now) if state is not None}
        return {str(project) for project in projects if project is not None}

    async def _take_turn(self) -> None:
        """Take SQLite's one write lock before reading: it has no row locks, and leaves out the `FOR UPDATE`."""
        if self.session.get_bind().dialect.name == "sqlite":
            nothing = update(MirroredTask).where(false()).values(minimal=MirroredTask.minimal)
            await self.session.execute(nothing.execution_options(synchronize_session=False))


async def waiting_set(reader: Reader, changed: set[str], moved: set[str]) -> set[str]:
    """Keys of the full rows whose `waiting_on` the change can move, read with what computing it needs."""
    session, touched = reader.session, changed | moved
    waiters = await namers(session, touched, [TaskLinkType.BLOCKER, TaskLinkType.DEPENDS_ON, TaskLinkType.SUB_ISSUE])
    parents = {key for key, _, link_type in waiters if link_type == TaskLinkType.SUB_ISSUE}
    blocked = {key for key, _, link_type in waiters if link_type != TaskLinkType.SUB_ISSUE}
    below = await descendants(session, changed | blocked)
    rows = [row for row in await reader.rows(changed | blocked | parents | below) if not row.minimal]
    await _context(reader, rows)
    return {row.key.lower() for row in rows}


async def _context(reader: Reader, rows: list[MirroredTask]) -> None:
    """Read the rows' ancestors, then what they all name: `compute.dependencies` reads their states."""
    chain = {row.key.lower(): row for row in rows}
    generation = rows
    for _ in range(MAX_ANCESTORS):
        generation = [r for r in await reader.rows(r.parent for r in generation) if r.key.lower() not in chain]
        if not generation:
            break
        chain |= {row.key.lower(): row for row in generation}
    await load_links(reader.session, chain.values())
    await reader.rows(link.named_key for row in chain.values() for link in row.links)
