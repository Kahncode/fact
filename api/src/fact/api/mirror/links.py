"""
The links between mirrored tasks (`task_links`), read both ways by an index.

`load_links` reads what some rows name; `namers` answers "who names these tasks", `descendants` the same along the
parent links, and `named_by_tasks` which keys a task still needs. Keys are compared case-insensitively.
"""

from collections.abc import Collection, Iterable, Iterator

from fact.core.task_mirror_models import MirroredTask, TaskLink, TaskLinkType
from sqlalchemy import exists, func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.sql import ColumnElement

MAX_ANCESTORS = 16  # GitHub nests sub-issues 8 levels deep; the bound only guards against a cycle
CHUNK = 5000  # keys per query: a statement takes at most 32,767 parameters


def lowered(keys: Iterable[str | None]) -> set[str]:
    return {k.lower() for k in keys if k}


def _chunks(keys: Iterable[str]) -> Iterator[list[str]]:
    ordered = sorted(keys)
    for start in range(0, len(ordered), CHUNK):
        yield ordered[start : start + CHUNK]


def references(row: MirroredTask) -> set[str]:
    """Keys the row names: its parent, sub-issues, blockers and `Depends on`, lower-cased."""
    return lowered(link.named_key for link in row.links)


async def load_links(session: AsyncSession, rows: Iterable[MirroredTask]) -> None:
    """Read the links of those of `rows` that do not hold theirs yet, in one query."""
    unread = {row.id: row for row in rows if "links" in inspect(row).unloaded}
    if not unread:
        return
    found: dict[int, list[TaskLink]] = {task_id: [] for task_id in unread}
    query = select(TaskLink).where(TaskLink.task_id.in_(sorted(unread))).execution_options(populate_existing=True)
    for link in await session.scalars(query):
        found[link.task_id].append(link)
    for task_id, row in unread.items():
        set_committed_value(row, "links", found[task_id])


async def namers(
    session: AsyncSession, keys: Iterable[str], link_types: Collection[TaskLinkType]
) -> list[tuple[str, str, str]]:
    """Return who names one of `keys` with a link of `link_types`: the task's key, the key it names, the link's type."""
    found: list[tuple[str, str, str]] = []
    for chunk in _chunks(keys):
        query = (
            select(MirroredTask.key, TaskLink.named_key, TaskLink.link_type)
            .join(TaskLink, TaskLink.task_id == MirroredTask.id)
            .where(func.lower(TaskLink.named_key).in_(chunk), TaskLink.link_type.in_(link_types))
        )
        found += [(key.lower(), named.lower(), link_type) for key, named, link_type in await session.execute(query)]
    return found


async def descendants(session: AsyncSession, roots: set[str]) -> set[str]:
    """Keys of every task below `roots` along the parent links, as deep as `compute.ancestors` walks."""
    seen, generation = set(roots), set(roots)
    for _ in range(MAX_ANCESTORS):
        generation = {key for key, _, _ in await namers(session, generation, [TaskLinkType.PARENT])} - seen
        if not generation:
            break
        seen |= generation
    return seen - roots


async def named_by_tasks(session: AsyncSession, keys: Iterable[str]) -> set[str]:
    """Return those of `keys` a full row names, with any link."""
    found: set[str] = set()
    for chunk in _chunks(keys):
        named = func.lower(TaskLink.named_key)
        query = select(named).join(MirroredTask, TaskLink.task_id == MirroredTask.id)
        found.update(await session.scalars(query.where(named.in_(chunk), MirroredTask.minimal.is_(False)).distinct()))
    return found


def has_link(*link_types: TaskLinkType) -> ColumnElement[bool]:
    """Whether the row names a task with a link of one of `link_types`, as SQL."""
    links = exists().where(TaskLink.task_id == MirroredTask.id, TaskLink.link_type.in_(link_types))
    return links.correlate(MirroredTask)


def named_outside(repos: Collection[str]) -> ColumnElement[bool]:
    """Whether a full row of no repository of `repos` (lower-cased) names the row, as SQL."""
    namer = aliased(MirroredTask)
    repo = func.lower(namer.repo)
    return (
        exists()
        .where(func.lower(TaskLink.named_key) == func.lower(MirroredTask.key), TaskLink.task_id == namer.id)
        .where(namer.minimal.is_(False), (namer.repo.is_(None)) | repo.not_in(sorted(repos)))
        .correlate(MirroredTask)
    )
