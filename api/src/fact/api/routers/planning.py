"""
Starting a planning run (`08-planning.md`, The planner): New task, and Plan (Continue on a closed draft).

`POST /projects/{project}/drafts` (New task) creates the project's next draft (`fact.api.drafts`), its body the
person's first message, and starts its planning run at once. `POST /projects/{project}/tasks/{key}/plan` (Plan) starts
the project's planning workflow (`workflows.plan`) on any of its tasks: an issue, an idea, a draft. Both are a person's
start (`start_task` with `plan`), so neither waits for its pool's cap nor for the task's dependencies or ancestors, and
both are refused (409) while the task has a run going, as any start is. Plan on a closed draft is Continue: the draft
opens again and the new run gets the handoff of its last one. A start that fails leaves no draft behind: a new draft
is removed, a reopened one closed again.
"""

from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project, by_task
from fact.api.deps import get_session
from fact.api.drafts import create_draft, draft_not_started, reopen_draft
from fact.api.mirror.store import find
from fact.api.projects import registered_ref
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.core.conversation import MESSAGE_MAX_CHARS
from fact.core.logging import get_logger
from fact.core.tasks import is_draft, parse_key
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class DraftIn(BaseModel):
    message: str = Field(min_length=1, max_length=MESSAGE_MAX_CHARS)  # the person's first message: the draft's body


class DraftStarted(BaseModel):
    key: str  # the draft, `fact:<project>/draft-<n>`
    run: RunStarted  # its planning run


async def _known(session: AsyncSession, project: str) -> None:
    if await registered_ref(session, project) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {project}")


async def _plan(request: Request, session: AsyncSession, project: str, key: str) -> RunStarted:
    body = RunStart(task_key=key, project=project, override_deps=True)  # planning waits on nothing
    return await start_task(request.app.state, body, session, plan=True, user=request.state.viewer.user_id)


@router.post(
    "/projects/{project}/drafts", dependencies=[project("write", by_project())], status_code=status.HTTP_201_CREATED
)
async def new_task(project: str, body: DraftIn, request: Request, session: Session) -> DraftStarted:
    """Create a draft (New task) whose body is the person's first message, and start its planning run at once."""
    if not body.message.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The message is blank")
    await _known(session, project)
    key = (await create_draft(session, project, body.message)).key
    try:
        started = await _plan(request, session, project, key)
    except Exception:  # a refusal, Temporal down or anything else: the draft got no run, so it goes
        await session.rollback()
        await draft_not_started(session, key)
        raise
    log.info("draft_started", task_key=key, run_id=started.run_id)
    await audit.record(session, request, "task.new", key, detail={"run_id": started.run_id})
    await session.commit()
    return DraftStarted(key=key, run=started)


@router.post(
    "/projects/{project}/tasks/{key:path}/plan",
    dependencies=[project("write", by_task())],
    status_code=status.HTTP_201_CREATED,
)
async def plan_task(project: str, key: str, request: Request, session: Session) -> RunStarted:
    """
    Plan: start the project's planning workflow on the task; 409 while it has a run going.

    On a closed draft this is Continue: the draft opens again and its new run gets the last one's handoff.
    """
    try:
        parse_key(key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    await _known(session, project)
    row = await find(session, key) if is_draft(key) else None
    closed = row.close_reason if row is not None and row.project == project and row.state == "closed" else None
    if row is not None and closed is not None:
        reopen_draft(row)
        await session.commit()
    try:
        started = await _plan(request, session, project, key)
    except Exception:
        if closed is not None:
            await session.rollback()
            await draft_not_started(session, key, closed)  # closed again as it was
        raise
    await audit.record(session, request, "task.plan", key, detail={"run_id": started.run_id})
    await session.commit()
    return started
