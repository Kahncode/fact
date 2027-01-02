"""
A harness of a runner pool, paused for its account's usage (`docs/spec/runner-pools.md`, A usage limit pauses a harness).

`{harness}` is the harness as it signs in, by its key (`fact.core.harness_needs.harness_key`, percent-encoded), such as
`claude-code` or `claude-code:ANTHROPIC_API_KEY`.

- `PUT /api/v1/pools/{project}/{pool}/harnesses/{harness}/pause` (`until`, `reason`, `label`): a runner of the pool, with
  its pool token, until `until`, which only ever moves later (`changed` false: it stays as it was). Nobody pauses a
  harness by hand.
- `DELETE` of the same path (a person only: an admin of the pool's project or a factory admin): resumes it, in the
  audit log, then fills the project's pools after the response.

What it holds is `fact.core.pool_choice.pause_for`'s. It shows in `GET /api/v1/pools` (`harness_pauses`).
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated

from fact.api import audit, harness_pauses
from fact.api.auth import RUNNER, USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import pool_writer, runner
from fact.api.auth.scope import caller_pools
from fact.api.deps import get_session
from fact.api.project_problem_inbox import keep_soon
from fact.api.routers.pool_pauses import PAUSE_REASON_MAX_CHARS, pool_defined, runner_name
from fact.api.scheduler import start_ready
from fact.core.harness_needs import MAX_KEY_CHARS
from fact.core.harness_pauses import HarnessPause
from fact.core.pools import pool_key
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
HarnessKey = Annotated[str, Path(max_length=MAX_KEY_CHARS)]


class HarnessPauseIn(BaseModel):
    until: datetime  # an offset-less time is UTC
    reason: str = Field(min_length=1, max_length=PAUSE_REASON_MAX_CHARS)
    label: str = Field(min_length=1, max_length=PAUSE_REASON_MAX_CHARS)  # how a person sees it (`HarnessOption`'s text)


class HarnessPauseSet(BaseModel):
    pause: HarnessPause  # the harness's stored pause after the call
    changed: bool  # false: `until` was not later than the stored one, which stays


def _own_pool(project: str, pool: str, request: Request) -> None:
    """403 when the caller is no runner of the path's pool; a dependency, so it answers before the body is read."""
    if (key := pool_key(project, pool)) not in caller_pools(request):
        raise HTTPException(HTTPStatus.FORBIDDEN, f"a runner pauses only its own pools' harnesses, not {key}'s")


@router.put(
    "/pools/{project}/{pool}/harnesses/{harness}/pause",
    dependencies=[RUNNER, runner(pool=True), Depends(_own_pool)],
)
async def pause_pool_harness(  # noqa: PLR0913, PLR0917 - the route's parameters
    project: str,
    pool: str,
    harness: HarnessKey,
    body: HarnessPauseIn,
    request: Request,
    session: Session,
    background: BackgroundTasks,
) -> HarnessPauseSet:
    """Pause a harness of the runner's pool until `until`, only ever later."""
    key = pool_key(project, pool)
    await pool_defined(request, session, key)
    pause, changed = await harness_pauses.pause_harness(
        session, key, harness, body.label, body.until, body.reason, runner_name(request)
    )
    if changed:
        background.add_task(keep_soon, request.app.state.settings, request.app.state.sessions, [project])
    return HarnessPauseSet(pause=pause, changed=changed)


@router.delete(
    "/pools/{project}/{pool}/harnesses/{harness}/pause",
    status_code=HTTPStatus.NO_CONTENT,
    dependencies=[
        USER,
        pool_writer(),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says(
                "Resume a harness of a runner pool of {}",
                "Resumed a harness of a runner pool of {}",
                f"The work waiting for it starts. {words.ADMIN}",
            ),
        ),
    ],
)
async def resume_pool_harness(  # noqa: PLR0913, PLR0917 - the route's parameters
    project: str, pool: str, harness: HarnessKey, request: Request, session: Session, background: BackgroundTasks
) -> Response:
    """Resume the pool's harness, then fill its project's free slots."""
    key = pool_key(project, pool)
    await pool_defined(request, session, key)
    if (resumed := await harness_pauses.clear(session, key, harness)) is not None:
        detail = {"harness": resumed.harness, "label": resumed.label}
        await audit.record(session, request, "pool.harness_resume", key, detail=detail)
        await session.commit()
        background.add_task(start_ready, request.app.state, project)
        background.add_task(keep_soon, request.app.state.settings, request.app.state.sessions, [project])
    return Response(status_code=HTTPStatus.NO_CONTENT)
