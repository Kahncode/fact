"""
The token a chat's agent reads fact with, for the runner that runs its turn (`docs/spec/chat-access.md`).

`POST /api/v1/runner/runs/{run_id}/chat-token` (`runner`) answers the API token of the person whose message the turn
answers (`fact.api.auth.chat_tokens`), the same at each of their turns. Refused with 403: a runner without the run's
pool (a GitHub runners job serves its own run), the factory's own credential, which runs no turn, and a person who
wrote nothing in the chat; with 409: a run that is no open chat, and a factory without accounts, which makes no token.
The value is in this answer alone. Never log it.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER, chat_tokens, signing_secret
from fact.api.auth.policy import runner
from fact.api.auth.scope import caller_run, pool_limit, require_run_pool
from fact.api.deps import get_session
from fact.api.lookups import run_or_404
from fact.core.enums import OPEN_RUN_STATUSES, RunTrigger
from fact.core.logging import get_logger
from fact.core.models import Run
from fact.core.runner_models import GitHubDispatch
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")
Session = Annotated[AsyncSession, Depends(get_session)]
log = get_logger(__name__)


class ChatTokenIn(BaseModel):
    user_id: int  # the person whose message the turn answers (`users.id`)


class ChatTokenOut(BaseModel):
    token: str
    expires_at: datetime


async def _require_serving(request: Request, session: AsyncSession, run: Run) -> None:
    """Refuse (403) any caller but a runner of the pool the run is on, or the run's own GitHub runners job."""
    await require_run_pool(request, session, run)
    if (pools := pool_limit(request)) is not None:
        serves = run.pool in pools
    else:
        job = select(GitHubDispatch.id).where(GitHubDispatch.run_id == run.id).limit(1)
        serves = caller_run(request) == run.id and await session.scalar(job) is not None
    if not serves:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"only a runner of the pool run {run.id} is on gets its chat's token")


@router.post("/runner/runs/{run_id}/chat-token", dependencies=[RUNNER, runner(run=True)])
async def issue_chat_token(run_id: str, body: ChatTokenIn, request: Request, session: Session) -> ChatTokenOut:
    """Answer the token of the person whose message the chat's turn answers; it only reads the chat's project."""
    run = await run_or_404(session, run_id)
    await _require_serving(request, session, run)
    if run.trigger != RunTrigger.PLAN or run.status not in OPEN_RUN_STATUSES:
        raise HTTPException(HTTPStatus.CONFLICT, f"run {run_id} is no open chat")
    if not await chat_tokens.wrote(session, run, body.user_id):
        raise HTTPException(HTTPStatus.FORBIDDEN, f"person {body.user_id} wrote nothing in run {run_id}")
    secret = signing_secret(request.app.state.settings)
    if request.app.state.auth.supabase is None or secret is None:
        raise HTTPException(HTTPStatus.CONFLICT, "this factory has no accounts: its chats get no token")
    token, expires_at = await chat_tokens.issue(session, secret, run.id, body.user_id)
    log.info("chat_token_issued", run_id=run.id, user_id=body.user_id)
    return ChatTokenOut(token=token, expires_at=expires_at)
