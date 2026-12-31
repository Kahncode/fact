"""
`POST /api/v1/runs`: Run now, and any start the factory asks for over HTTP (`fact.api.start_task.start_task`).

A project's `member` starts its runs (Run now): the route's policy is `write` on the project its body names
(`fact.api.auth.resolvers.by_start`), and the start looks for the task in that project alone, so a task of another
project is not found. The fields only the factory's own processes set (`FACTORY_FIELDS`: a scheduled start, overriding
dependencies, no handoff note) are a factory admin's or the service's alone.

A start in a project quiet until now waits for a runner to serve it (`fact.api.waiting_starts`): `start_next` is called after the
response, as its runners may still be there.
"""

from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.access import is_factory_admin
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_start
from fact.api.authors import author_of
from fact.api.deps import get_session
from fact.api.scheduler import start_ready
from fact.api.start_task import RunStart, RunStarted, start_task
from fact.core.models import Project
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER, project("write", by_start())])

Session = Annotated[AsyncSession, Depends(get_session)]


# each field only the factory's own processes set, with the value a person's start has (the UI's Run now sends it)
FACTORY_FIELDS: dict[str, object] = {"override_deps": False, "scheduled": False, "handoff": True, "restart_of": None}


def factory_fields(body: RunStart) -> list[str]:
    """Return the fields of `body` set away from a person's start: only a factory admin or the service may set them."""
    return [name for name, value in FACTORY_FIELDS.items() if getattr(body, name) != value]


@router.post(
    "/runs",
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says("Start a run of {}", "Started a run of {}", words.SPENDS),
            starts_run=True,
        )
    ],
)
async def start_run(body: RunStart, request: Request, session: Session, background: BackgroundTasks) -> RunStarted:
    """
    Start the task's workflow; the new run gets the handoff note its last run left (`RunInput.handoff_run_id`).

    The task is looked for in the project the policy resolved alone (an operator naming none: in every project); a
    field only the factory sets is 403 for anyone but a factory admin or the service.
    """
    viewer = request.state.viewer
    if not is_factory_admin(viewer) and (reserved := factory_fields(body)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Only a factory admin may set {', '.join(reserved)}")
    if (resolved := getattr(request.state, "project", None)) is not None:  # none: an operator's start by key alone
        body = body.model_copy(update={"project": resolved.name})
    author = await author_of(request, session)
    run_now = body.restart_of is None and not body.scheduled  # the factory's starts have their own refusals
    started = await start_task(request.app.state, body, session, user=viewer.user_id, author=author, run_now=run_now)
    project_row = await session.scalar(select(Project).where(Project.name == started.project))
    await audit.record(session, request, "run.start", started.run_id, project=project_row)
    await session.commit()
    if started.waiting:  # its runners may still serve the project: it starts now then
        background.add_task(start_ready, request.app.state, started.project)
    return started
