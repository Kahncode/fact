"""
Chats (`docs/spec/ui-chats.md`, Chats; `fact.api.chats`): the list of a person's unsettled chats.

`GET /projects/{project}/chats` lists a project's (an AI edit counts for its subject; anyone's on a public project, none
unread for a visitor), `GET /chats` those of every project the person's pages list (`access.listed`), newest message
first. `GET /projects/{project}/chat-count` and `GET /chat-count` count those that are the person's turn, by the same
access rules, so a page showing the count alone never loads the list. `POST /runs/{run_id}/chat/read` marks the chat of a run's task read by the person who opened it, for them alone:
like an Inbox item's read, it is a write, so a `viewer` of the project gets 403 (an anonymous visitor 401) and their
list stays as it is.
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.access import listed_ids
from fact.api.auth.policy import listed, project
from fact.api.auth.resolvers import by_project, by_run
from fact.api.chat_schemas import ChatCount, ChatOut
from fact.api.chats import count_your_turn, list_chats, mark_read
from fact.api.deps import get_session
from fact.core.models import Project, Run
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


async def _only(session: AsyncSession, name: str) -> frozenset[int]:
    """Return the id of the project `name`, alone; 404 when it is unknown."""
    project_id = await session.scalar(select(Project.id).where(Project.name == name))
    if project_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown project: {name}")
    return frozenset({project_id})


@router.get("/projects/{project}/chats", dependencies=[project("read", by_project(), anonymous=True)])
async def project_chats(project: str, request: Request, session: Session) -> list[ChatOut]:
    """List the project's unsettled chats (its AI edits included), newest message first."""
    return await list_chats(request, session, await _only(session, project))


@router.get("/projects/{project}/chat-count", dependencies=[project("read", by_project(), anonymous=True)])
async def project_chat_count(project: str, request: Request, session: Session) -> ChatCount:
    """Count the project's chats that are the person's turn: those its list gives as `your_turn`."""
    return await count_your_turn(request, session, await _only(session, project))


@router.get("/chats", dependencies=[listed()])
async def chats(request: Request, session: Session) -> list[ChatOut]:
    """List the unsettled chats of every project the person's pages list, newest message first."""
    return await list_chats(request, session, listed_ids(request.state.viewer))


@router.get("/chat-count", dependencies=[listed()])
async def chat_count(request: Request, session: Session) -> ChatCount:
    """Count the chats that are the person's turn in every project their pages list."""
    return await count_your_turn(request, session, listed_ids(request.state.viewer))


@router.post(
    "/runs/{run_id}/chat/read",
    dependencies=[project("write", by_run())],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def read_chat(run_id: str, request: Request, session: Session) -> Response:
    """Mark the chat of the run's task read by this person; the service, which is no person, marks nothing."""
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    user_id = request.state.viewer.user_id
    if user_id is not None:
        await mark_read(session, user_id, run.task_key)
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
