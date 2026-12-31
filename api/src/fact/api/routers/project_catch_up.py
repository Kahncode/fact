"""
`POST /api/v1/projects/{project}/catch-up`: catch a quiet project up from GitHub as a person opens it.

The UI calls it as it opens a project that is `quiet` for someone who may write to it (`fact.api.sync.catch_up`): a
read-only viewer or a public visitor is 403 or 401, and sees what fact last read. It answers at once, the reading goes
on after the response, and open pages hear of what changed as of any sync's. It does nothing for a project that is not
quiet, or caught up a few minutes ago. A project still onboarding goes live if its home is ready, as a foreman pass does.
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_project
from fact.api.deps import get_session
from fact.api.onboarding_activation import activate_waiting
from fact.api.sync.catch_up import OPENING_BOX, catch_up, claim
from fact.core.logging import get_logger
from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


class CatchUpOut(BaseModel):
    started: bool  # false: nothing to do, the project is not quiet or was caught up a few minutes ago


@router.post(
    "/projects/{project}/catch-up",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[
        project("write", by_project()),
        chat_act(ChatLevel.EASY, words.says("Read {} again from GitHub", "Read {} again from GitHub", words.AGAIN)),
    ],
)
async def catch_up_project(project: str, request: Request, session: Session, background: BackgroundTasks) -> CatchUpOut:
    """Read a quiet project again from GitHub after the response, at most once every few minutes."""
    started = await claim(session, project)
    if started:
        background.add_task(_opened, request.app.state, project)
    return CatchUpOut(started=started)


async def _opened(state: State, name: str) -> None:
    await catch_up(state, name, OPENING_BOX)
    try:
        await activate_waiting(state, [name])
    except Exception:
        log.exception("project_activation_failed", project=name)
