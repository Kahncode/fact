"""
Discard a planning draft, or end its chat (`planning-sessions.md`, Drafts): `POST .../tasks/{key}/draft/discard` and `/end`.

A draft is what an uncommitted planning session keeps between runs: the proposal, the conversation, the work branch
and the agent's saved session (`fact.api.planning_sessions.latest_draft`). Discard deletes it: it cancels the planning
run when one is open (reason `discarded`; that run pushes nothing more, `fact.sdk.checkpoints`) and waits for it to
end, since a checkpoint push already under way finishes and would recreate the branch; then it deletes the work
branch in each of the project's repositories where it exists, through the App
(`fact.api.draft_branches`), marks the run's `proposal` output `discarded` (after which `latest_draft` finds none and
Plan starts afresh), closes a session task, or a results chat's, `dropped` and resolves its `chat_open`. The runs and the
conversation stay, as history.

The work branch is the draft's own (`fact.core.tasks.planning_branch`), `fact/plan/<...>`, never the task's branch,
which Discard never touches. Refused (409) unless the
task's last run is an uncommitted planning run (open or ended, not discarded already), and while the work branch has
an open PR.

End chat ends a chat that has nothing to write or send, in the same steps, with the state `ended`: the chat is kept, in
Chats' History. Its session task, or results chat's, closes `completed`; any other task stays as it is, its hold or gate
still waiting. Refused (409) also while the agent works or the chat holds something (`fact.api.chat_ends`).
"""

from typing import Annotated

from fact.api import audit
from fact.api.auth import USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project
from fact.api.auth.resolvers import by_task
from fact.api.chat_ends import refuse_end
from fact.api.counted_runs import last_open_or_started
from fact.api.deps import get_session
from fact.api.lookups import project_or_404
from fact.api.mirror.store import find
from fact.api.planning_drafts import DraftEnded, end_draft
from fact.api.planning_sessions import COMPLETED, DROPPED, close_session_task, proposal_settled
from fact.api.repository_confirmations import project_repositories
from fact.api.routers.interactive import live_session
from fact.core.enums import OPEN_RUN_STATUSES, RunOutcome, RunTrigger
from fact.core.models import Run
from fact.core.run_output_keys import DISCARDED, ENDED
from fact.core.tasks import is_session_task, parse_key, results_chat_of
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[USER])

Session = Annotated[AsyncSession, Depends(get_session)]


async def _draft_run(session: AsyncSession, project_id: int, key: str) -> Run:
    """Return the run holding the task's draft; 409 when its last run is not an uncommitted planning run."""
    run = await last_open_or_started(session, key, project_id=project_id)
    if run is None or run.trigger != RunTrigger.PLAN or run.outcome == RunOutcome.SUCCEEDED:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{key} has no planning draft: the last run is no uncommitted plan"
        )
    if await proposal_settled(session, run.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"{key}'s planning draft is gone: discarded, ended, or the task answered"
        )
    return run


async def discard(request: Request, session: AsyncSession, project_id: int, key: str, repos: list[str]) -> DraftEnded:
    """
    Discard the draft of task `key`, whose runs are in project `project_id`, its work branch in `repos`; not committed.

    The module docstring's steps: 409 when the task has no draft or its work branch has an open PR; the caller audits and commits.
    """
    run = await _draft_run(session, project_id, key)
    discarded = await end_draft(request, session, run, repos, DISCARDED)
    await _close_own_task(session, key, DROPPED)
    return discarded


async def _close_own_task(session: AsyncSession, key: str, reason: str) -> None:
    """Close the chat's task with `reason` when it is the chat's own: a session task, or a results chat's."""
    task = await find(session, key) if is_session_task(key) or results_chat_of(key) else None
    if task is not None and task.state == "open":
        await close_session_task(session, task, reason)


def _check_key(key: str) -> None:
    try:
        parse_key(key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.post(
    "/projects/{project}/tasks/{key:path}/draft/discard",
    dependencies=[
        project("write", by_task()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says(
                "Discard the draft of {}",
                "Discarded the draft of {}",
                "The work branch and the proposal are deleted. This cannot be undone.",
            ),
            own=True,
        ),
    ],
)
async def discard_draft(project: str, key: str, request: Request, session: Session) -> DraftEnded:
    """Discard the task's planning draft (module docstring); 409 when it has none or its work branch has an open PR."""
    _check_key(key)
    row = await project_or_404(session, project)
    discarded = await discard(request, session, row.id, key, await project_repositories(session, row))
    detail = {"run_id": discarded.run_id, "deleted": discarded.deleted_branches}
    await audit.record(session, request, "task.discard", key, detail=detail)
    await session.commit()
    return discarded


@router.post(
    "/projects/{project}/tasks/{key:path}/draft/end",
    dependencies=[
        project("write", by_task()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says("End the chat of {}", "Ended the chat of {}", "It writes nothing, and goes to History."),
            own=True,
        ),
    ],
)
async def end_chat(project: str, key: str, request: Request, session: Session) -> DraftEnded:
    """
    End chat: end a chat that has nothing to write or send, its run open or over (module docstring).

    409 when the task has no draft or its work branch has an open PR, while the agent works, and while the chat holds a
    plan, an answer, an ending, or a change of a file.
    """
    _check_key(key)
    row = await project_or_404(session, project)
    run = await _draft_run(session, row.id, key)
    live = (await live_session(request, session, run.id))[1] if run.status in OPEN_RUN_STATUSES else None
    await refuse_end(session, run, live)
    ended = await end_draft(request, session, run, await project_repositories(session, row), ENDED)
    await _close_own_task(session, key, COMPLETED)
    await audit.record(session, request, "task.end_chat", key, detail={"run_id": ended.run_id})
    await session.commit()
    return ended
