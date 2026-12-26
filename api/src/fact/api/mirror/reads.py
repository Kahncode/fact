"""
Narrow reads of the task mirror for the scheduler and the Tasks page: the rows a question needs, never the whole table.

The rules stay in Python (`fact.api.mirror.compute`); SQL only narrows the rows they run over, to a superset of the
answer, so a rule applied to what is read answers as it would over every row:

- `with_ancestors`: some rows and every ancestor they reach, read a generation at a time, what
  `compute.not_ready_ancestor` walks.
- `with_references`: some rows and their sub-issues, what the Tasks page shows of them.
- `with_dependencies`: some rows, their ancestors and sub-issues, what says all they depend on, done or not.
- `with_blockers`: some rows, their ancestors and the dependencies they wait on, what says whether a human task is due.
- `previewed_rows`: a project's first tasks the scheduler offers, held or not, in start order, and `offered_counts` how
  many there are: what the preview shows. `offering` says which projects have one at all.
- `candidate_rows`: a page of a project's rows nothing obvious holds, in start order, what `start_next` picks from: it
  reads a few pages at most, however many tasks are ready.

The mirror keeps every closed task and grows with every project, so a read of it all on each scheduler pass or page
view grows without bound, and on the hosted factory crossed the database's egress quota.
"""

from collections.abc import Collection, Iterable

from fact.api.mirror.compute import Rows, labels_name
from fact.api.mirror.conditions import Condition, empty, offered, running, start_order_sql
from fact.api.mirror.issue import TRUSTED
from fact.api.mirror.links import MAX_ANCESTORS, load_links
from fact.api.mirror.store import find_many
from fact.core.enums import RunStatus
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.base import INTERNAL_PREFIX
from fact.core.tasks.github_fields import READY_LABEL
from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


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
    """`rows`, their links read, with their sub-issues: what the Tasks page reads of other rows."""
    found: Rows = {r.key.lower(): r for r in rows}
    await load_links(session, found.values())
    await _add(session, found, [k for r in list(found.values()) for k in r.sub_issues], set())
    return found


async def with_dependencies(session: AsyncSession, rows: Iterable[MirroredTask]) -> Rows:
    """`rows` with their ancestors, links read, and their sub-issues: what `compute.dependencies` reads of them."""
    rows = list(rows)
    asked: set[str] = set()
    found = await with_ancestors(session, rows, asked)
    await load_links(session, found.values())
    await _add(session, found, [k for r in rows for k in r.sub_issues], asked)
    return found


async def with_blockers(session: AsyncSession, rows: Iterable[MirroredTask]) -> Rows:
    """`rows` with their ancestors and the dependencies they wait on: what `compute.human_waits_on` reads of them."""
    rows = list(rows)
    asked: set[str] = set()
    found = await with_ancestors(session, rows, asked)
    await _add(session, found, [k for r in rows for k in r.waiting_on or []], asked)
    return found


def _run_in_progress() -> ColumnElement[bool]:
    """Whether the row's task has a run of its project not finished: the scheduler never offers it."""
    runs = select(Run.id).join(Project, Project.id == Run.project_id)
    return exists(
        runs.where(
            Run.task_key == MirroredTask.key, Project.name == MirroredTask.project, Run.status != RunStatus.FINISHED
        )
    )


async def previewed_rows(session: AsyncSession, project: str, *, limit: int) -> list[MirroredTask]:
    """Read the project's first `limit` tasks the scheduler offers, held or not, in start order."""
    query = select(MirroredTask).where(MirroredTask.project == project, offered(), not_(running()))
    return list(await session.scalars(query.order_by(*start_order_sql()).limit(limit)))


async def offered_counts(session: AsyncSession, projects: Collection[str], *where: Condition) -> dict[str, int]:
    """Count the tasks the scheduler offers in each of `projects`, held or not (those matching `where`)."""
    query = select(MirroredTask.project, func.count(MirroredTask.id)).where(
        MirroredTask.project.in_(sorted(projects)), offered(), not_(running()), *where
    )
    return {str(name): int(count) for name, count in await session.execute(query.group_by(MirroredTask.project))}


async def offering(session: AsyncSession, projects: Collection[str], *where: Condition) -> set[str]:
    """Return those of `projects` with a task the scheduler offers (matching `where`), stopping at each one's first."""
    first = exists().where(MirroredTask.project == Project.name, offered(), not_(running()), *where)
    query = select(Project.name).where(Project.name.in_(sorted(projects)), first.correlate(Project))
    return set(await session.scalars(query))


async def candidate_rows(
    session: AsyncSession, project: str, *where: Condition, offset: int, limit: int
) -> list[MirroredTask]:
    """
    Read a page of the project's rows nothing obvious holds (matching `where`), in start order: a superset of the candidates.

    SQL leaves out what holds a task by itself (not ready, not trusted, `fact:needs-human`, a dependency, a run in
    progress); the rest (an internal task's rules, a parent not ready, the failure cap) is decided on the page in Python.
    """
    issue_ready = and_(labels_name(READY_LABEL), MirroredTask.trust == TRUSTED)
    query = (
        select(MirroredTask)
        .where(
            MirroredTask.project == project,
            MirroredTask.minimal.is_(False),
            MirroredTask.state == "open",
            or_(MirroredTask.key.startswith(INTERNAL_PREFIX, autoescape=True), issue_ready),
            not_(labels_name(NEEDS_HUMAN)),
            empty(MirroredTask.waiting_on),
            not_(_run_in_progress()),
            *where,
        )
        .order_by(*start_order_sql())
        .offset(offset)
        .limit(limit)
    )
    return list(await session.scalars(query))
