"""
What keeps a chat from ending with End chat (`docs/spec/planning-sessions.md`, End chat): work going on, or kept.

End chat writes nothing and deletes the work branch, so it is refused (409) while the agent works, its last turn is being
saved or an action runs, and while the chat holds something to write or send (`refuse_end`): a part of its proposal
(`HELD`), or a file its work branch changes. Those files are the ones its checkpoint steps recorded (`outputs.changes`,
`fact.worker.plan_changes`), the source of the page's Spec tab. The page hides End chat on the same answer, which a
chat's run gives (`RunDetail.changed_file`).
"""

from typing import Any

from fact.api.chat_rule import same_task
from fact.core.enums import RunOutcome, RunTrigger, StepOutcome
from fact.core.gates import SessionState, SessionStatus
from fact.core.models import Run, RunOutputRow, Step
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fastapi import HTTPException, status
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

CHECKPOINT_STAGE = "checkpoint"  # `fact.sdk.checkpoints`, which the API never imports
# the parts of a proposal a click writes or sends, and what each is to the person
HELD = {
    "create": "a task to create",
    "edit": "a task to edit",
    "close": "a task to close",
    "answer": "an answer to send",
    "gate_answer": "an answer to send",
    "ending": "a next step to take",
    "fact_pr": "a `.fact/` PR to open",
}


def _working(live: SessionStatus) -> bool:
    return live.state != SessionState.WAITING or live.saving or live.queued is not None


async def refuse_end(session: AsyncSession, run: Run, live: SessionStatus | None) -> None:
    """Refuse (409) to end the chat whose last run is `run` while it works or holds something; `live`: an open run's session."""
    if live is not None and _working(live):
        raise HTTPException(status.HTTP_409_CONFLICT, "The agent is working: end the chat once it is done")
    output = live.output if live is not None else None
    proposal = (await _stored_proposal(session, run) if output is None else output) or {}
    held = next((what for key, what in HELD.items() if proposal.get(key)), None)
    if held is None and (path := await changed_file(session, run)) is not None:
        held = f"a change of {path}"
    if held is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The chat holds {held}: finish with it, or discard the chat")


async def _stored_proposal(session: AsyncSession, run: Run) -> dict[str, Any] | None:
    query = select(RunOutputRow.data).where(RunOutputRow.run_id == run.id, RunOutputRow.key == PROPOSAL_KEY)
    return await session.scalar(query)


async def changed_file(session: AsyncSession, run: Run) -> str | None:
    """
    Return a file the chat's work branch changes, by its latest checkpoint that read them; None when it changes none.

    A run that resumed a draft records a checkpoint only once it has something to push, so the earlier runs of the chat
    count, back to the one that ended the task's chat before it.
    """
    chat, ended = aliased(Run), aliased(Run)
    settled = exists().where(
        RunOutputRow.run_id == ended.id, RunOutputRow.key == PROPOSAL_KEY, RunOutputRow.state.in_(SETTLED_PROPOSALS)
    )
    before = (
        select(func.max(ended.created_at))
        .where(ended.project_id == run.project_id, func.lower(ended.task_key) == run.task_key.lower())
        .where(ended.trigger == RunTrigger.PLAN, or_(ended.outcome == RunOutcome.SUCCEEDED, settled))
        .scalar_subquery()
    )
    path = Step.outputs["changes"][0]["path"].as_string()
    query = (
        select(path)
        .join(chat, chat.id == Step.run_id)
        .join(Run, same_task(Run, chat))
        .where(Run.id == run.id, chat.trigger == RunTrigger.PLAN)
        .where(or_(before.is_(None), chat.created_at > before))
        # one that failed may have read no file; one that passed read them all
        .where(Step.stage_id == CHECKPOINT_STAGE, or_(Step.outcome == StepOutcome.PASSED, path.is_not(None)))
        .order_by(chat.created_at.desc(), Step.attempt.desc())
        .limit(1)
    )
    return await session.scalar(query)
