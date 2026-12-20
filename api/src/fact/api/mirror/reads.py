"""
Narrow reads of the task mirror for the scheduler and the Tasks page: the rows a question needs, never the whole table.

The rules stay in Python (`fact.api.mirror.compute`); SQL only narrows the rows they run over, to a superset of the
answer, so a rule applied to what is read answers as it would over every row:

- `ready_rows`: the open full rows of some projects that may be ready (an internal task, or an issue whose labels name
  `fact:ready`), what `compute.is_ready` then decides on.
- `with_ancestors`: those rows and every ancestor they reach, read a generation at a time, what
  `compute.not_ready_ancestor` walks.
- `with_references`: also each row's sub-issues and the dependencies it waits on, what the Tasks page shows of them.
- `candidate_rows`: a page of a project's rows nothing obvious holds, in start order, what `start_next` picks from: it
  reads a few pages at most, however many tasks are ready.

The mirror keeps every closed task and grows with every project, so a read of it all on each scheduler pass or page
view grows without bound, and on the hosted factory crossed the database's egress quota.
"""

from collections.abc import Iterable

from fact.api.mirror.compute import MAX_ANCESTORS, Rows
from fact.api.mirror.issue import TRUSTED
from fact.api.mirror.store import find_many
from fact.core.enums import RunStatus
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.base import INTERNAL_PREFIX
from fact.core.tasks.github_fields import READY_LABEL
from fact.core.types import PRIORITIES
from sqlalchemy import ColumnElement, String, and_, case, cast, exists, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


def _labels_name(label: str) -> ColumnElement[bool]:
    """Whether the row's labels may hold `label`, compared case-insensitively: the JSON text holds it quoted."""
    return func.lower(cast(MirroredTask.labels, String)).contains(f'"{label.lower()}"', autoescape=True)


async def ready_rows(session: AsyncSession, projects: Iterable[str], *, key: str | None = None) -> list[MirroredTask]:
    """Read the open full rows of `projects` (task `key` alone when given) that may be ready: a superset of `is_ready`."""
    names = sorted(set(projects))
    if not names:
        return []
    query = select(MirroredTask).where(
        MirroredTask.project.in_(names),
        MirroredTask.minimal.is_(False),
        MirroredTask.state == "open",
        or_(MirroredTask.key.startswith(INTERNAL_PREFIX, autoescape=True), _labels_name(READY_LABEL)),
    )
    if key is not None:
        query = query.where(func.lower(MirroredTask.key) == key.lower())
    return list(await session.scalars(query))


async def _add(session: AsyncSession, found: Rows, keys: Iterable[str], asked: set[str]) -> list[MirroredTask]:
    """Read the rows of `keys` not read or asked for yet into `found`; return those read."""
    wanted = {k.lower() for k in keys} - found.keys() - asked
    asked |= wanted
    read = await find_many(session, wanted)
    found.update(read)
    return list(read.values())


async def with_ancestors(session: AsyncSession, rows: Iterable[MirroredTask], asked: set[str] | None = None) -> Rows:
    """`rows` by lower-cased key, with every ancestor the chain reaches; it stops at a parent the mirror lacks."""
    found: Rows = {r.key.lower(): r for r in rows}
    asked = asked if asked is not None else set()
    generation = list(found.values())
    for _ in range(MAX_ANCESTORS):
        generation = await _add(session, found, (r.parent for r in generation if r.parent), asked)
        if not generation:
            break
    return found


async def with_references(session: AsyncSession, rows: Iterable[MirroredTask]) -> Rows:
    """`rows` with their ancestors, sub-issues and the dependencies they wait on: what the Tasks page reads of them."""
    rows = list(rows)
    asked: set[str] = set()
    found = await with_ancestors(session, rows, asked)
    referenced = [k for r in rows for k in [*(r.sub_issues or []), *(r.waiting_on or [])]]
    await _add(session, found, referenced, asked)
    return found


async def project_rows(session: AsyncSession, project: str, states: Iterable[str]) -> list[MirroredTask]:
    """Read the project's full rows in `states` (`open`, `closed`)."""
    query = select(MirroredTask).where(
        MirroredTask.project == project, MirroredTask.minimal.is_(False), MirroredTask.state.in_(sorted(set(states)))
    )
    return list(await session.scalars(query))


def _empty(column: ColumnElement[object]) -> ColumnElement[bool]:
    """Whether a JSON list column is empty: stored `[]` (or null, which the rules read as empty)."""
    return or_(column.is_(None), cast(column, String).in_(["[]", "null"]))


def start_order_sql() -> list[ColumnElement[object]]:
    """
    `fact.core.scheduler.start_order` in SQL: effective priority, an internal task after every issue, then the key.

    Within a repository a key's length then its text is the issue number's order; across repositories it is close
    enough, as the candidates are put in `start_order` again once read.
    """
    rank = case({p: i for i, p in enumerate(PRIORITIES)}, value=MirroredTask.effective_priority, else_=len(PRIORITIES))
    internal = case((MirroredTask.key.startswith(INTERNAL_PREFIX, autoescape=True), 1), else_=0)
    return [rank, internal, func.length(MirroredTask.key), MirroredTask.key]


def _run_in_progress() -> ColumnElement[bool]:
    """Whether the row's task has a run of its project not finished: the scheduler never offers it."""
    runs = select(Run.id).join(Project, Project.id == Run.project_id)
    return exists(
        runs.where(
            Run.task_key == MirroredTask.key, Project.name == MirroredTask.project, Run.status != RunStatus.FINISHED
        )
    )


async def candidate_rows(session: AsyncSession, project: str, *, offset: int, limit: int) -> list[MirroredTask]:
    """
    Read a page of the project's rows nothing obvious holds, in start order: a superset of the candidates there.

    SQL leaves out what holds a task by itself (not ready, not trusted, `fact:needs-human`, a dependency, a run in
    progress); the rest (an internal task's rules, a parent not ready, the failure cap) is decided on the page in Python.
    """
    issue_ready = and_(_labels_name(READY_LABEL), MirroredTask.trust == TRUSTED)
    query = (
        select(MirroredTask)
        .where(
            MirroredTask.project == project,
            MirroredTask.minimal.is_(False),
            MirroredTask.state == "open",
            or_(MirroredTask.key.startswith(INTERNAL_PREFIX, autoescape=True), issue_ready),
            not_(_labels_name(NEEDS_HUMAN)),
            _empty(MirroredTask.waiting_on),
            not_(_run_in_progress()),
        )
        .order_by(*start_order_sql())
        .offset(offset)
        .limit(limit)
    )
    return list(await session.scalars(query))
