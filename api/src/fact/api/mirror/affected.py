"""
The rows a change to some tasks can move, read a generation at a time: what an incremental `derived.refresh` works on.

A change is given as two sets of keys: the rows that *changed* (any field: a hydrated issue, a created, closed or
deleted task), and the rows they *referenced* before or after it (parent, sub-issues, blockers, `Depends on`, what
they waited on), whose state a hydrate writes too and whose priority a changed row may have raised. By the rules of
`fact.api.mirror.compute`:

- `waiting_on` (with `gated_by` and the `waits_on_*`) moves for a changed row and every descendant (a task inherits its ancestors' blockers and
  `Depends on`), and for any changed or referenced row's waiters: the rows listing it as a blocker or in `Depends on`
  with their descendants, and the rows listing it as a sub-issue. Its context is each of those rows' ancestors and
  what they and their ancestors reference.
- `effective_priority` moves for every row reachable along `waiting_on` from the rows above, before and after the
  change; it is recomputed from those rows and every row of their project that waits on them, directly or not.

A reverse lookup ("who lists X as a blocker") is a SQL filter on a list's JSON text, a superset the rows read then
confirm, never a read of every row.
"""

from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from fact.api.mirror.compute import MAX_ANCESTORS, Rows
from fact.api.mirror.store import find_many
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import ColumnElement, String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

CHUNK = 100  # keys per query: a filter of a few hundred `LIKE`s stays cheap to plan

LISTS = ("sub_issues", "blockers", "depends_on", "waiting_on")


def lowered(keys: Iterable[str | None]) -> set[str]:
    return {k.lower() for k in keys if k}


def chunks(keys: Iterable[str]) -> Iterator[list[str]]:
    ordered = sorted(keys)
    for start in range(0, len(ordered), CHUNK):
        yield ordered[start : start + CHUNK]


def lists_any(column: ColumnElement[object], keys: Iterable[str]) -> ColumnElement[bool]:
    """Whether a JSON list of keys may name one of `keys`, compared case-insensitively: the JSON text holds it quoted."""
    text = func.lower(cast(column, String))
    return or_(*(text.contains(f'"{k.lower()}"', autoescape=True) for k in keys))


def references(row: MirroredTask | None) -> set[str]:
    """Keys the row names: its parent, sub-issues, blockers, `Depends on` and what it waits on, lower-cased."""
    if row is None:
        return set()
    return lowered([row.parent, *(row.sub_issues or []), *row.blockers, *row.depends_on, *(row.waiting_on or [])])


def _names(row: MirroredTask, lists: Iterable[str], keys: set[str]) -> bool:
    return any(k.lower() in keys for name in lists for k in getattr(row, name) or [])


@dataclass
class Reader:
    """The rows read for one change, by lower-cased key; a key is asked for once, found or not."""

    session: AsyncSession
    found: Rows = field(default_factory=dict)
    asked: set[str] = field(default_factory=set)

    def keep(self, rows: Iterable[MirroredTask]) -> list[MirroredTask]:
        rows = list(rows)
        for row in rows:
            self.found.setdefault(row.key.lower(), row)
            self.asked.add(row.key.lower())
        return rows

    async def rows(self, keys: Iterable[str | None]) -> list[MirroredTask]:
        """Return the rows of `keys` the mirror has, read now unless read or asked for before."""
        wanted = lowered(keys)
        if missing := wanted - self.found.keys() - self.asked:
            self.asked |= missing
            self.found.update(await find_many(self.session, missing))
        return [self.found[k] for k in sorted(wanted) if k in self.found]

    async def listing(self, keys: set[str], lists: tuple[str, ...], *where: ColumnElement[bool]) -> list[MirroredTask]:
        """Read the rows whose `lists` name one of `keys` (and match `where`)."""
        found: list[MirroredTask] = []
        for chunk in chunks(keys):
            columns = [getattr(MirroredTask, name) for name in lists]
            query = select(MirroredTask).where(or_(*(lists_any(c, chunk) for c in columns)), *where)
            found += [r for r in await self.session.scalars(query) if _names(r, lists, set(chunk))]
        return self.keep(found)

    async def children(self, keys: set[str]) -> list[MirroredTask]:
        found: list[MirroredTask] = []
        for chunk in chunks(keys):
            found += await self.session.scalars(select(MirroredTask).where(func.lower(MirroredTask.parent).in_(chunk)))
        return self.keep(found)


async def descendants(reader: Reader, roots: set[str]) -> set[str]:
    """Keys of every row below `roots` along `parent`, as deep as `compute.ancestors` walks."""
    seen, generation = set(roots), set(roots)
    for _ in range(MAX_ANCESTORS):
        generation = lowered(r.key for r in await reader.children(generation)) - seen
        if not generation:
            break
        seen |= generation
    return seen - roots


async def waiting_set(reader: Reader, changed: set[str], referenced: set[str]) -> set[str]:
    """Keys of the full rows whose `waiting_on` the change can move, read with what computing it needs."""
    moved = changed | referenced
    blocked = lowered(r.key for r in await reader.listing(moved, ("blockers", "depends_on")))
    parents = lowered(r.key for r in await reader.listing(moved, ("sub_issues",), MirroredTask.minimal.is_(False)))
    below = await descendants(reader, changed | blocked)
    await reader.rows(changed)
    keys = changed | blocked | parents | below
    await _context(reader, [reader.found[k] for k in keys if k in reader.found])
    return {k for k in keys if k in reader.found and not reader.found[k].minimal}


async def _context(reader: Reader, rows: list[MirroredTask]) -> None:
    """Read the rows' ancestors, then what they all reference: `compute.dependencies` reads their states."""
    chain, generation = list(rows), rows
    walked: set[str] = set()
    for _ in range(MAX_ANCESTORS):
        walked |= lowered(r.key for r in generation)
        generation = [r for r in await reader.rows(r.parent for r in generation) if r.key.lower() not in walked]
        if not generation:
            break
        chain += generation
    await reader.rows(k for r in chain for k in [*(r.sub_issues or []), *r.blockers, *r.depends_on])


async def reachable(reader: Reader, seeds: set[str], before: dict[str, list[str]]) -> set[str]:
    """
    Keys reachable along `waiting_on` from `seeds`, through what they waited on `before` the change too.

    Past a row that did not change, the walk goes only where a waiter's priority can: full rows of the same project.
    """
    reached, frontier = set(seeds), set(seeds)
    while frontier:
        steps: list[tuple[MirroredTask | None, str]] = []
        for key in frontier:
            row = reader.found.get(key)
            if key in seeds:
                steps += [(None, k) for k in lowered([*before.get(key, []), *(row.waiting_on if row else [])])]
            elif row is not None and not row.minimal:
                steps += [(row, k) for k in lowered(row.waiting_on or [])]
        await reader.rows(k for _, k in steps)
        frontier = set()
        for source, key in steps:
            target = reader.found.get(key)
            if key in reached or target is None or target.minimal:
                continue
            if source is None or target.project == source.project:
                reached.add(key)
                frontier.add(key)
    return reached


async def waiters(reader: Reader, targets: set[str]) -> set[str]:
    """Keys of every full row waiting on one of `targets` of its own project, directly or through others."""
    found: set[str] = set()
    frontier = targets
    while frontier:
        by_project: dict[str, set[str]] = defaultdict(set)
        for key in frontier:
            row = reader.found.get(key)
            if row is not None and not row.minimal and row.project is not None:
                by_project[row.project].add(key)
        frontier = set()
        for project, keys in sorted(by_project.items()):
            rows = await reader.listing(
                keys, ("waiting_on",), MirroredTask.project == project, MirroredTask.minimal.is_(False)
            )
            frontier |= lowered(r.key for r in rows) - targets - found
        found |= frontier
    return found
