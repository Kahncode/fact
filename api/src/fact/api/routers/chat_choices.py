"""
A chat's choices for the composer's model picker (`docs/spec/ui-chats.md`, The model picker; `fact.api.chat_choices`).

`GET /projects/{project}/chat-choices` serves a new chat's: its project's chat workflow's (`workflows.chat`) step,
every choice open but one no runner pool of the project can run, the pick the first a pool can; `blocked` says why a new
chat cannot start, when none can. `GET /runs/{id}/chat/choices` serves an
open or paused chat's: the pick it runs on (the session's, else the draft's saved one), and once it started on a
harness the choices of another one off, "New chat only". A chat whose step offers no choice gets `step` null: no picker.
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project, by_run
from fact.api.chat_choices import ChatChoices, chat_choices, step_choices
from fact.api.deps import get_session
from fact.api.lookups import project_or_404, run_or_404
from fact.api.planning_sessions import latest_draft
from fact.api.pool_loads import pool_loads
from fact.api.pools import project_config, run_pools
from fact.api.projects import ref_of
from fact.api.routers.human import WORKER_TIMEOUT, run_handle
from fact.api.version_needs import RunVersion, workflow_needs
from fact.core.config_files import ConfigError
from fact.core.enums import RunStatus
from fact.core.gates import STATUS, SessionStatus, WorkflowStatus
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.pool_choice import usable
from fact.core.project_config import project_pools
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import WorkflowQueryFailedError
from temporalio.service import RPCError

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/projects/{project}/chat-choices", dependencies=[project("read", by_project())])
async def new_chat_choices(project: str, request: Request, session: Session) -> ChatChoices:
    """Return a new chat's choices: its project's chat workflow's step, the default picked; none without one."""
    row = await project_or_404(session, project)
    try:
        config = await project_config(request.app.state.settings, ref_of(row))
    except ConfigError:  # its chat says why it cannot start
        return ChatChoices()
    if not (workflow := config.workflows.chat):
        return ChatChoices()
    known = await workflow_needs(session, RunVersion(row.id), workflow)
    pools = await pool_loads(session, project_pools(row.name, config))
    return chat_choices(step_choices(row, workflow), known, pools, None, started=False)


async def _live(request: Request, session: AsyncSession, run_id: str) -> SessionStatus | None:
    """Return the open run's session as its workflow says; None when it is in none or does not answer."""
    _, handle = await run_handle(request, session, run_id)
    try:
        live = await handle.query(STATUS, result_type=WorkflowStatus, rpc_timeout=WORKER_TIMEOUT)
    except (WorkflowQueryFailedError, RPCError) as exc:
        log.info("chat_choices_status_unread", run_id=run_id, error=str(exc))
        return None
    return live.session


@router.get("/runs/{run_id}/chat/choices", dependencies=[project("read", by_run())])
async def run_chat_choices(run_id: str, request: Request, session: Session) -> ChatChoices:
    """Return an open or paused chat's choices, with the pick it runs on; another harness's are off once started."""
    run = await run_or_404(session, run_id)
    row = await session.get(Project, run.project_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    settings = request.app.state.settings
    pools = usable(await pool_loads(session, await run_pools(settings, session, run)), built_in=run.built_in)
    known = await workflow_needs(session, RunVersion(row.id, run.built_in, run.worker_version), run.workflow_type)
    if run.status != RunStatus.FINISHED:  # it runs on its session's pick
        live = await _live(request, session, run_id)
        step = step_choices(row, run.workflow_type, live.stage_id if live is not None else None)
        return chat_choices(step, known, pools, live.choice if live is not None else None, started=True)
    draft = await latest_draft(session, run.project_id, run.task_key)
    saved = draft.saved if draft is not None and draft.run.id == run.id else None
    step = step_choices(row, run.workflow_type, saved.stage_id if saved is not None else None)
    return chat_choices(step, known, pools, saved.choice if saved is not None else None, started=saved is not None)
