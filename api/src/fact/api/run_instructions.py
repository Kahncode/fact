"""
Instructions for a task's next run (`docs/spec/asking-a-person.md`, Instructions): given on Done, Reschedule or Run now.

A person's text is stored pending (`pending_instructions`, `add`), with them as its author, in the transaction of the
release or in the one that inserts the run's row. Every start (`fact.api.routers.run_start.start_task`) reads the task's
pending ones (`pending`), passes them in `RunInput.instructions`, and once Temporal took the run marks them taken by it
and records each in the task's conversation under it (`take`): a start that fails takes none, so the next start gets
them.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from fact.core.conversation import AuthorType, MessageSource, RunInstruction
from fact.core.conversation_models import PendingInstruction, TaskMessage
from fact.core.gates import NOTE_MAX_CHARS
from fact.core.models import Project, Run
from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

INSTRUCTIONS_MAX_CHARS = NOTE_MAX_CHARS  # as a gate's note: longer is refused (422), never cut


@dataclass(frozen=True)
class Pending:
    """A pending instruction as read before a start: its row id and what the run gets."""

    id: int
    instruction: RunInstruction


async def add(session: AsyncSession, project: str, task_key: str, author: str, text: str) -> None:
    """
    Add `text` pending for the task's next run, in the caller's transaction; blank text adds nothing.

    Text the same author already has pending for the task adds nothing either: a Run now that failed keeps its text
    pending and its form still holds it, so starting again must not give the run the text twice.
    """
    body = text.strip()
    if not body:
        return
    project_id = await session.scalar(select(Project.id).where(Project.name == project))
    if project_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project {project} is not in the database")
    same = select(PendingInstruction.id).where(
        PendingInstruction.project_id == project_id,
        func.lower(PendingInstruction.task_key) == task_key.lower(),
        PendingInstruction.run_id.is_(None),
        PendingInstruction.author == author,
        PendingInstruction.body == body,
    )
    if await session.scalar(same.limit(1)) is not None:
        return
    at = datetime.now(UTC)
    session.add(PendingInstruction(project_id=project_id, task_key=task_key, author=author, body=body, at=at))


async def pending(session: AsyncSession, project_id: int, task_key: str) -> list[Pending]:
    """Return the task's instructions no run took yet, oldest first."""
    query = (
        select(PendingInstruction)
        .where(
            PendingInstruction.project_id == project_id,
            func.lower(PendingInstruction.task_key) == task_key.lower(),
            PendingInstruction.run_id.is_(None),
        )
        .order_by(PendingInstruction.at, PendingInstruction.id)
    )
    rows = (await session.scalars(query)).all()
    return [Pending(row.id, RunInstruction(author=row.author, at=_utc(row.at), text=row.body)) for row in rows]


async def take(session: AsyncSession, run: Run, taken: list[Pending]) -> None:
    """Mark `taken` as the run's and add each to the task's conversation under it, in the caller's transaction."""
    if not taken:
        return
    ids = [each.id for each in taken]
    mark = update(PendingInstruction).where(PendingInstruction.id.in_(ids)).values(run_id=run.id)
    await session.execute(mark.execution_options(synchronize_session=False))
    for each in taken:
        session.add(
            TaskMessage(
                project_id=run.project_id,
                task_key=run.task_key,
                run_id=run.id,
                key=f"instructions-{each.id}",
                author_type=AuthorType.PERSON,
                author=each.instruction.author,
                source=MessageSource.INSTRUCTIONS,
                body=each.instruction.text,
                at=each.instruction.at,
            )
        )


def _utc(at: datetime) -> datetime:
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)  # SQLite drops the zone
