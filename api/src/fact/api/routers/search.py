"""
The header's search box over HTTP: `GET /search?q=` finds projects, tasks and runs (`docs/spec/ui.md`).

Keyboard and search there says what it is for.

One database read per sort of result, plain SQL that SQLite and Postgres both run, fast enough for each key press; never a live
tracker read, and no transcript, body or comment is searched.

- Projects by name, anywhere in it.
- Tasks, from the task mirror's full rows (a task the sync has not read yet is not found), open and closed: by key
  (anywhere in it), by issue number (`123` or `#123`: the key ends with `#123`, in any project), or by every word of the
  text in the title, in any order. Ranked: the exact key or number first, then a title starting with the text, then the
  other matches; within each, open before closed, then the most recently updated.
- Runs by id prefix, or by their task: its key (anywhere in it; a number matches the issue number only) or every word
  in its mirrored title; newest first.

Each match is case-insensitive, and only the viewer's own projects are searched (`listed`: their projects, the tasks
and runs of those; every project for the service), or one of them alone (`project`: a form that picks a task). `addable` keeps the tasks alone that can be added to the
benchmarks (`fact.api.benchmark_eligibility`).
"""

import re
from datetime import datetime
from typing import Annotated, Any

from fact.api.auth import USER
from fact.api.auth.access import listed_ids
from fact.api.auth.policy import listed
from fact.api.benchmark_eligibility import addable
from fact.api.deps import get_session
from fact.api.mirror.compute import (
    MAX_ANCESTORS,
    Rows,
    has_label,
    human_waits,
    is_human,
    is_marked_ready,
    is_ready,
    not_ready_ancestor,
)
from fact.api.run_start import ACTIVE_STATUSES
from fact.core.db import byte_order
from fact.core.enums import RunOutcome, RunStatus
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import is_issue
from fact.core.tasks.github_fields import IDEA_LABEL
from fact.core.tasks.views import TaskState, open_state
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import ColumnElement, Select, and_, case, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER, listed()])

Session = Annotated[AsyncSession, Depends(get_session)]

SEARCH_DEFAULT = 5
SEARCH_MAX = 20

_NUMBER = re.compile(r"#?(\d+)")


class SearchProject(BaseModel):
    name: str


class SearchTask(BaseModel):
    key: str
    title: str
    project: str
    # the task's state as the Tasks page decides it from the mirror (a not-ready ancestor blocks it) (`closed` for a closed task)
    state: TaskState
    updated_at: datetime | None  # the tracker's, as last mirrored
    # marked ready, waiting on nothing and no run going: what Run now needs, as the mirror has it
    can_start: bool


class SearchRun(BaseModel):
    id: str
    project: str
    task_key: str
    task_title: str | None  # from the task mirror; None before its task is mirrored
    status: RunStatus
    outcome: RunOutcome | None
    created_at: datetime


class SearchResults(BaseModel):
    projects: list[SearchProject]
    tasks: list[SearchTask]
    runs: list[SearchRun]


def _lower(column: ColumnElement[str]) -> ColumnElement[str]:
    return func.lower(column)


def _has(column: ColumnElement[str], text: str) -> ColumnElement[bool]:
    return _lower(column).contains(text.lower(), autoescape=True)


def _number(text: str) -> str | None:
    """Read the issue number `text` names (`123`, `#123`), else None."""
    match = _NUMBER.fullmatch(text)
    return match.group(1) if match else None


def _is_number(key: ColumnElement[str], number: str | None) -> ColumnElement[bool]:
    """Match the task key of issue `number` (`gh:owner/repo#123`), in any repository."""
    return key.endswith(f"#{number}", autoescape=True) if number else false()


def _has_words(column: ColumnElement[str], text: str) -> ColumnElement[bool]:
    """Match every word of `text` somewhere in the column, in any order."""
    return and_(*(_has(column, word) for word in text.split()))


Ids = frozenset[int] | None  # the projects searched: `listed`'s, None for every one


def _in(query: Select[Any], column: ColumnElement[Any], ids: Ids, *, by_name: bool = False) -> Select[Any]:
    """Keep the rows whose project, its id in `column` (its name `by_name`), is one of `ids`."""
    if ids is None:
        return query
    if by_name:
        return query.where(column.in_(select(Project.name).where(Project.id.in_(ids))))
    return query.where(column.in_(ids))


async def _only(session: AsyncSession, name: str, ids: Ids) -> frozenset[int]:
    """Narrow `ids` to the project `name`; none when it is not one of them."""
    found = await session.scalar(select(Project.id).where(Project.name == name))
    return frozenset() if found is None or (ids is not None and found not in ids) else frozenset({found})


async def _projects(session: AsyncSession, text: str, limit: int, ids: Ids) -> list[SearchProject]:
    query = select(Project.name).where(_has(Project.name, text)).order_by(byte_order(Project.name)).limit(limit)
    query = _in(query, Project.id, ids)
    return [SearchProject(name=name) for name in (await session.scalars(query)).all()]


async def _with_ancestors(session: AsyncSession, found: list[MirroredTask]) -> Rows:
    """Load the found rows, every ancestor row the mirror has and a human task's dependencies, by lower-cased key."""
    rows: Rows = {t.key.lower(): t for t in found}
    wanted = {t.parent.lower() for t in found if t.parent}
    for _ in range(MAX_ANCESTORS):
        wanted -= rows.keys()
        if not wanted:
            break
        parents = (await session.scalars(select(MirroredTask).where(func.lower(MirroredTask.key).in_(wanted)))).all()
        rows |= {p.key.lower(): p for p in parents}
        wanted = {p.parent.lower() for p in parents if p.parent}
    # a human task's open dependencies: whether it is due (`human_waits`)
    deps = {k.lower() for t in found if is_human(t) for k in t.waiting_on or []} - rows.keys()
    if deps:
        rows |= {
            d.key.lower(): d
            for d in await session.scalars(select(MirroredTask).where(func.lower(MirroredTask.key).in_(deps)))
        }
    return rows


def _task_view(row: MirroredTask, rows: Rows, running: set[str]) -> SearchTask:
    gated = not_ready_ancestor(row, rows) if is_issue(row.key) else None
    state = open_state(
        closed=row.state == "closed",
        needs_human=has_label(row, NEEDS_HUMAN),
        running=row.key.lower() in running,
        ready=is_marked_ready(row),
        blocked_by=[*([gated] if gated else []), *(row.waiting_on or [])],
        idea=has_label(row, IDEA_LABEL),
        human_waits=human_waits(row, rows),
    )
    return SearchTask(
        key=row.key,
        title=row.title,
        project=row.project or "",
        state=state,
        updated_at=row.updated_at,
        can_start=state == TaskState.ready and is_ready(row),  # an issue whose text is not trusted never starts
    )


async def _tasks(session: AsyncSession, text: str, limit: int, ids: Ids, *, past: bool) -> list[SearchTask]:
    number = _number(text)
    exact = or_(_lower(MirroredTask.key) == text.lower(), _is_number(MirroredTask.key, number))
    rank = case((exact, 0), (_lower(MirroredTask.title).startswith(text.lower(), autoescape=True), 1), else_=2)
    query = (
        select(MirroredTask)
        .where(
            MirroredTask.minimal.is_(False),
            MirroredTask.project.is_not(None),
            or_(exact, _has(MirroredTask.key, text), _has_words(MirroredTask.title, text)),
        )
        .order_by(
            rank,
            case((MirroredTask.state == "closed", 1), else_=0),
            MirroredTask.updated_at.desc().nulls_last(),
            MirroredTask.key,
        )
        .limit(limit)
    )
    if past:
        query = query.where(addable())
    found = list((await session.scalars(_in(query, MirroredTask.project, ids, by_name=True))).all())
    active = select(func.lower(Run.task_key)).where(
        Run.status.in_(ACTIVE_STATUSES), func.lower(Run.task_key).in_([t.key.lower() for t in found])
    )
    running = set((await session.scalars(active)).all())
    rows = await _with_ancestors(session, found)
    return [_task_view(t, rows, running) for t in found]


async def _runs(session: AsyncSession, text: str, limit: int, ids: Ids) -> list[SearchRun]:
    number = _number(text)
    by_key = _is_number(Run.task_key, number) if number else _has(Run.task_key, text)
    query = (
        select(Run, Project.name, MirroredTask.title)
        .join(Project, Project.id == Run.project_id)
        .outerjoin(MirroredTask, MirroredTask.id == Run.task_id)
        .where(
            or_(
                _lower(Run.id).startswith(text.lower(), autoescape=True),
                by_key,
                _has_words(MirroredTask.title, text),
            )
        )
        .order_by(Run.created_at.desc(), Run.id)
        .limit(limit)
    )
    return [
        SearchRun(
            id=run.id,
            project=project,
            task_key=run.task_key,
            task_title=title,
            status=run.status,
            outcome=run.outcome,
            created_at=run.created_at,
        )
        for run, project, title in (await session.execute(_in(query, Run.project_id, ids))).all()
    ]


@router.get("/search")
async def search(  # noqa: PLR0913 - the route's parameters
    request: Request,
    session: Session,
    *,
    q: Annotated[
        str, Query(max_length=200, description="Case-insensitive: a key, an issue number (`123`, `#123`), title words")
    ] = "",
    limit: Annotated[
        int, Query(ge=1, le=SEARCH_MAX, description="At most this many of each sort of result")
    ] = SEARCH_DEFAULT,
    project: Annotated[str | None, Query(max_length=200, description="Search this project alone")] = None,
    benchmarkable: Annotated[bool, Query(description="Only the tasks that can be added to the benchmarks")] = False,
) -> SearchResults:
    """
    Find projects, tasks and runs; nothing for no text.

    Projects by name, tasks (open and closed, ranked) by key, issue number or title words, runs by id prefix or task.
    """
    text = q.strip()
    if not text:
        return SearchResults(projects=[], tasks=[], runs=[])
    ids = listed_ids(request.state.viewer)
    if project is not None:
        ids = await _only(session, project, ids)
    return SearchResults(
        projects=await _projects(session, text, limit, ids),
        tasks=await _tasks(session, text, limit, ids, past=benchmarkable),
        runs=await _runs(session, text, limit, ids),
    )
