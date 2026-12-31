"""
The chats whose turn it is for a person who wrote in them: what their devices and the cards of fact in front show.

The database tells the open chats where the agent or fact spoke last. What the reply asks of the person only the
chat's workflow knows (`read_states`), and a chat that goes on by itself after it waits on no one yet.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from fact.api.auth.access import Viewer, acts_in
from fact.api.authors import author_name
from fact.api.chat_schemas import ReadyState
from fact.api.chat_states import read_statuses, reply_state
from fact.api.temporal import TemporalConnection
from fact.core.access_models import User
from fact.core.conversation import AuthorType
from fact.core.conversation_models import TaskMessage
from fact.core.enums import OPEN_RUN_STATUSES, RunTrigger
from fact.core.models import MirroredTask, Project, Run, RunOutputRow
from fact.core.run_output_keys import PROPOSAL_KEY, SETTLED_PROPOSALS
from fact.core.tasks import gate_of_chat, results_chat_of
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

CHAT_KEY = "chat:"  # what a chat's key among the things that wait starts with
STATE_WORDS: Mapping[ReadyState, str] = {
    "your_turn": "your turn",
    "ready_to_commit": "ready to commit",
    "ready_for_pr": "ready for PR",
}

# What each chat asks of its person, by run: None while it goes on by itself; one left out was not asked, their turn
type States = Mapping[str, ReadyState | None]


@dataclass(frozen=True)
class WaitingChat:
    """An open chat the person wrote in, where the agent or fact spoke last."""

    run_id: str
    key: str
    title: str
    project: str
    message_id: int  # its last reply
    said_at: datetime
    state: ReadyState


async def read_states(temporal: TemporalConnection, session: AsyncSession, run_ids: Iterable[str]) -> States:
    """Ask the workflow of each of these chats what its last reply asks of the person."""
    runs = list(await session.scalars(select(Run).where(Run.id.in_(set(run_ids)))))
    statuses = await read_statuses(temporal, session, runs)
    return {run.id: reply_state(run.task_key, statuses.get(run.id)) for run in runs}


async def waiting_chats(session: AsyncSession, user: User, viewer: Viewer, states: States) -> list[WaitingChat]:
    """Return the chats that wait on the person, in the projects they may act in, by what `states` says of each."""
    said = aliased(TaskMessage)
    last = select(said.id).where(said.run_id == Run.id).order_by(said.at.desc(), said.id.desc()).limit(1)
    wrote = exists().where(
        said.project_id == Run.project_id,
        said.task_key == Run.task_key,
        said.author_type == AuthorType.PERSON,
        said.author == author_name(user),
    )
    settled = exists().where(
        RunOutputRow.run_id == Run.id, RunOutputRow.key == PROPOSAL_KEY, RunOutputRow.state.in_(SETTLED_PROPOSALS)
    )
    query = (
        select(Run.id, Run.task_key, Project.name, TaskMessage.id, TaskMessage.at)
        .add_columns(MirroredTask.title, MirroredTask.state)
        .select_from(Run)
        .join(Project, Project.id == Run.project_id)
        .join(TaskMessage, TaskMessage.id == last.correlate(Run).scalar_subquery())
        .outerjoin(MirroredTask, func.lower(MirroredTask.key) == func.lower(Run.task_key))
        .where(
            Run.trigger == RunTrigger.PLAN,
            Run.status.in_(OPEN_RUN_STATUSES),
            Run.project_id.in_(acts_in(viewer)),
            TaskMessage.author_type != AuthorType.PERSON,
            wrote,
            ~settled,
        )
    )
    found = []
    for run_id, key, project, message_id, at, title, task_state in await session.execute(query):
        ends_with_task = gate_of_chat(key) is not None or results_chat_of(key) is not None
        if ends_with_task and task_state != "open":  # settled: its gate, or its runs
            continue
        if (state := states.get(run_id, "your_turn")) is not None:
            found.append(WaitingChat(run_id, key, title or key, project, message_id, at, state))
    return found
