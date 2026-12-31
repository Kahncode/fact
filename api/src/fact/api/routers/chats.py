"""
Chats (`docs/spec/ui-chats.md`, Chats; `fact.api.chats`): the list of a person's unsettled chats, and its History.

`GET /projects/{project}/chats` lists a project's (anyone's on a public project, none
unread for a visitor), `GET /chats` those of every project the person's pages list (`access.listed`), newest message
first. `GET /projects/{project}/chat-count` and `GET /chat-count` count those that are the person's turn, by the same
access rules, so a page showing the count alone never loads the list.
`GET /projects/{project}/chat-history` and `GET /chat-history` give the settled ones a page at a time, searched with `q`,
by those rules too (`docs/spec/chat-history.md`; `fact.api.chat_history`). `GET /projects/{project}/chat-about` names
what a new chat opened over a page is about (`fact.api.chat_about`). `POST /runs/{run_id}/chat/read` marks the chat of a run's task read by the person who opened it, for them alone:
like an Inbox item's read, it is a write, so a `viewer` of the project gets 403 (an anonymous visitor 401) and their
list stays as it is.
"""

from typing import Annotated

from fact.api.auth import USER
from fact.api.auth.access import listed_ids
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import listed, project
from fact.api.auth.resolvers import by_project, by_run
from fact.api.chat_about import chat_about
from fact.api.chat_about_schemas import ChatAbout, ChatAboutIn
from fact.api.chat_history import chat_history
from fact.api.chat_schemas import ChatCount, ChatHistoryPage, ChatOut
from fact.api.chats import count_your_turn, list_chats, mark_read
from fact.api.deps import get_session
from fact.api.lookups import project_id_or_404, project_or_404, run_or_404
from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]
Search = Annotated[str, Query(max_length=200, description="Every word is in the chat's title or its messages.")]
Limit = Annotated[int, Query(ge=1, le=100)]
After = Annotated[str | None, Query(description="The `run_id` of the last chat of the page before.")]


async def _only(session: AsyncSession, name: str) -> frozenset[int]:
    """Return the id of the project `name`, alone; 404 when it is unknown."""
    project_id = await project_id_or_404(session, name)
    return frozenset({project_id})


@router.get("/projects/{project}/chats", dependencies=[project("read", by_project(), anonymous=True)])
async def project_chats(project: str, request: Request, session: Session) -> list[ChatOut]:
    """List the project's unsettled chats, newest message first."""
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


@router.get("/projects/{project}/chat-about", dependencies=[project("read", by_project())])
async def what_chat_is_about(
    project: str, request: Request, session: Session, about: Annotated[ChatAboutIn, Query()]
) -> ChatAbout:
    """Name what a new chat opened over a page is about, before its first message; 404 when the project has no such thing."""
    owner = await project_or_404(session, project)
    return await chat_about(request.app.state.settings, session, owner, about)


@router.get("/projects/{project}/chat-history", dependencies=[project("read", by_project(), anonymous=True)])
async def project_chat_history(
    project: str, session: Session, q: Search = "", limit: Limit = 30, after: After = None
) -> ChatHistoryPage:
    """List the project's chats that ended, newest ended first."""
    return await chat_history(session, await _only(session, project), q=q, limit=limit, after=after)


@router.get("/chat-history", dependencies=[listed()])
async def every_chat_history(
    request: Request, session: Session, q: Search = "", limit: Limit = 30, after: After = None
) -> ChatHistoryPage:
    """List the chats that ended in every project the person's pages list, newest ended first."""
    return await chat_history(session, listed_ids(request.state.viewer), q=q, limit=limit, after=after)


@router.post(
    "/runs/{run_id}/chat/read",
    dependencies=[project("write", by_run()), chat_act(ChatLevel.NEVER)],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def read_chat(run_id: str, request: Request, session: Session) -> Response:
    """Mark the chat of the run's task read by this person; the service, which is no person, marks nothing."""
    run = await run_or_404(session, run_id)
    user_id = request.state.viewer.user_id
    if user_id is not None:
        await mark_read(session, user_id, run.task_key)
        await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
