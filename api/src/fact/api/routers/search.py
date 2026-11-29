"""
The header's search box over HTTP: `GET /search?q=` finds projects, tasks and runs (`11-ui-and-notifications.md`).

One database read, fast enough for each key press: projects by name, tasks from the task mirror by key or title (its
open full rows, so a task the sync has not read yet is not found), runs by id, task key or task title. Each match is
case-insensitive and anywhere in the field. Transcripts are not searched.
"""

from datetime import datetime
from typing import Annotated

from fact.api.auth import USER
from fact.api.deps import get_session
from fact.api.run_rows import ORDER
from fact.api.run_start import ACTIVE_STATUSES
from fact.core.models import MirroredTask, Project, Run
from fact.core.tasks.github_fields import READY_LABEL
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]

SEARCH_DEFAULT = 5
SEARCH_MAX = 20


class SearchProject(BaseModel):
    name: str


class SearchTask(BaseModel):
    key: str
    title: str
    project: str
    # marked ready, waiting on nothing and no run going: what Run now needs, as the mirror has it
    can_start: bool


class SearchRun(BaseModel):
    id: str
    project: str
    task_key: str
    task_title: str | None  # from the task mirror; None before its task is mirrored
    status: str
    outcome: str | None
    created_at: datetime


class SearchResults(BaseModel):
    projects: list[SearchProject]
    tasks: list[SearchTask]
    runs: list[SearchRun]


def _has(column: ColumnElement[str], text: str) -> ColumnElement[bool]:
    return func.lower(column).contains(text.lower(), autoescape=True)


async def _projects(session: AsyncSession, text: str, limit: int) -> list[SearchProject]:
    query = select(Project.name).where(_has(Project.name, text)).order_by(Project.name).limit(limit)
    return [SearchProject(name=name) for name in (await session.scalars(query)).all()]


async def _tasks(session: AsyncSession, text: str, limit: int) -> list[SearchTask]:
    exact = func.lower(MirroredTask.key) == text.lower()
    query = (
        select(MirroredTask)
        .where(
            MirroredTask.minimal.is_(False),
            MirroredTask.project.is_not(None),
            or_(MirroredTask.state.is_(None), MirroredTask.state != "closed"),
            or_(_has(MirroredTask.key, text), _has(MirroredTask.title, text)),
        )
        .order_by(exact.desc(), MirroredTask.key)
        .limit(limit)
    )
    found = (await session.scalars(query)).all()
    active = select(func.lower(Run.task_key)).where(
        Run.status.in_(ACTIVE_STATUSES), func.lower(Run.task_key).in_([t.key.lower() for t in found])
    )
    running = set((await session.scalars(active)).all())
    return [
        SearchTask(
            key=t.key,
            title=t.title,
            project=t.project or "",
            can_start=(
                READY_LABEL.lower() in (label.lower() for label in t.labels)
                and not t.waiting_on
                and t.key.lower() not in running
            ),
        )
        for t in found
    ]


async def _runs(session: AsyncSession, text: str, limit: int) -> list[SearchRun]:
    query = (
        select(Run, Project.name, MirroredTask.title)
        .join(Project, Project.id == Run.project_id)
        .outerjoin(MirroredTask, MirroredTask.id == Run.task_id)
        .where(or_(_has(Run.id, text), _has(Run.task_key, text), _has(MirroredTask.title, text)))
        .order_by(*ORDER)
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
        for run, project, title in (await session.execute(query)).all()
    ]


@router.get("/search")
async def search(
    session: Session,
    q: Annotated[str, Query(max_length=200, description="Case-insensitive, anywhere in the field")] = "",
    limit: Annotated[int, Query(ge=1, le=SEARCH_MAX, description="At most this many of each kind")] = SEARCH_DEFAULT,
) -> SearchResults:
    """Find projects by name, open tasks by key or title, and runs by id, task key or task title; nothing for no text."""
    text = q.strip()
    if not text:
        return SearchResults(projects=[], tasks=[], runs=[])
    return SearchResults(
        projects=await _projects(session, text, limit),
        tasks=await _tasks(session, text, limit),
        runs=await _runs(session, text, limit),
    )
