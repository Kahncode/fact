"""
What a chat on a tracker task, or a scheduled one, is told at each start of a session (`RunInput.opening_context`).

The task's text is the session's own (`RunInput.task`). This adds what else its agent must know
(`docs/spec/planning-sessions.md`, Sessions on existing tasks): what the chat goes on from, its PR in review
(`fact.api.chat_reviews`) or the conversation of the chat before it; the task's closing; and the run its work is in.
"""

from fact.api.chat_continuation import conversation
from fact.api.mirror.store import find
from fact.api.planning_sessions import created_tasks, last_session, proposal_state
from fact.api.run_start import active_run_id
from fact.api.task_run_waits import run_waits
from fact.core.enums import RunOutcome
from fact.core.models import Project, Run
from fact.core.run_output_keys import ANSWERED, ENDED
from fact.core.tasks import is_chat_task
from sqlalchemy.ext.asyncio import AsyncSession

CLOSED = (
    "## The task is closed\n\n"
    "`{key}` is closed, and this chat goes on after it. Its plan leaves the task as it is: set the subject to `stays`,"
    " edit nothing of the task and give no answer on it. What is left to do goes in new tasks, or in edits of others."
)
WORKING = (
    "## The task's run\n\n"
    "Run `{run}` works on `{key}` while you talk: it is {status}{stage}{waits}. It goes on whatever this chat does, and"
    " nothing you write changes or stops it. A correction to what it does goes to that run as an instruction, which the"
    " person sends on the run's page: say so, and give them the words to send."
)


async def task_context(session: AsyncSession, project: Project, key: str, review: str = "") -> str:
    """Return the context of the next session of the chat on task `key`; `review`: what its PR in review gives it."""
    if is_chat_task(key):
        return review
    parts = [review or await _earlier(session, project, key), await _closed(session, key)]
    return "\n\n".join(filter(None, [*parts, await _working(session, project, key)]))


async def _earlier(session: AsyncSession, project: Project, key: str) -> str:
    """Return the conversation the chat goes on from, once it was committed, answered or ended; "" for a draft, or afresh."""
    run = await last_session(session, project.id, key)
    if run is None:
        return ""
    if run.outcome == RunOutcome.SUCCEEDED:
        created = await created_tasks(session, run.id)
        opening = ["Continues this chat, which was committed. Plan what follows, never the same again."]
        if created:
            opening += ["", "## The tasks it created", "", "Propose edits to them, or new ones.", ""]
            opening += [f"- {each}" for each in created]
    else:
        state = await proposal_state(session, run.id)
        if state == ENDED:
            opening = ["Continues this chat, which ended with nothing to write."]
        elif state == ANSWERED:
            opening = ["Continues this chat, which an answer given on the task ended: its plan was not written."]
        else:
            return ""
    return "\n".join([*opening, "", *await conversation(session, key)]).rstrip()


async def _closed(session: AsyncSession, key: str) -> str:
    row = await find(session, key)
    return CLOSED.format(key=key) if row is not None and row.state == "closed" else ""


async def _working(session: AsyncSession, project: Project, key: str) -> str:
    """Return the run that works on the task: its state, its stage and what it waits for; "" without one."""
    run_id = await active_run_id(session, project.name, key)
    run = await session.get(Run, run_id) if run_id is not None else None
    if run is None:
        return ""
    where = (await run_waits(session, [run])).get(run.id)
    stage = f", at its stage {where.stage.label}" if where is not None and where.stage is not None else ""
    waits = f", and waits for: {where.waiting_for}" if where is not None and where.waiting_for is not None else ""
    return WORKING.format(run=run.id, key=key, status=run.status, stage=stage, waits=waits)
