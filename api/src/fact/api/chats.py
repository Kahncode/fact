"""
Chats (`docs/spec/ui-chats.md`, Chats): every interactive session not settled yet, newest message first.

A chat is a task's last session run (open, or one that started: a start that never reached Temporal is skipped),
whatever work run goes beside it or followed it (trigger `plan`: a planning session, a gate's chat or one on results, each a run of its own project). It is
settled, and left out, once that run succeeded (a plan committed,
a gate answered), its draft was discarded, End chat ended it or an answer on its task settled it (its `proposal` output
`discarded`, `ended` or `answered`, `fact.api.chat_answers`).
A chat whose commit opened a `.fact/` PR stays, `in_review`, until its change set is recorded merged or closed,
whatever became of its task. A chat whose task is closed is settled once its run ended, however it ended (one
stopped after its PR merged, an abandoned setup); one a message went on with after the closing stays until it is
settled itself. A gate's chat is settled as soon as its task closed: its gate
was answered, or its run ended (`fact.api.gate_chats`). So is a chat on results: the runs it asked for started, or its
PR ended (`fact.api.results_chats`). `fact.api.chat_rule` is that rule, in SQL; the settled ones are the list's History
(`fact.api.chat_history`).

Its state (`ChatState`) comes from that run, the task's conversation and, where the agent or fact spoke last in the open
run, its session, which only its workflow knows: `fact.api.chat_states` has the rule, and says when a chat going on by
itself is `paused` instead.

Unread is per person (`fact.core.conversation_models.ChatRead`): a chat whose last message is not a person's and is
newer than the reader's last opening of it (`mark_read`). A reader who is no person (an anonymous visitor of a public
project, the service) has read nothing and has nothing unread: every chat reads `unread` false.

`count_your_turn` counts the list's `your_turn` chats, for the badges of the Chats tabs, without loading the list: the
open runs, who spoke last in each, which chats have a request open and, as the list does, what its session is doing.
"""

from datetime import datetime
from typing import Any

from fact.api.chat_requests import has_request, open_chats
from fact.api.chat_rule import open_chat, said_in_chat
from fact.api.chat_schemas import ChatCount, ChatOut, ChatState, ChatWorkflow
from fact.api.chat_states import WORKING, chat_state, read_statuses
from fact.api.run_holds import paused_runs
from fact.core.attached_files import file_names
from fact.core.chat_files import ChatFile, with_captions
from fact.core.conversation import AuthorType
from fact.core.conversation_models import ChatRead, TaskMessage
from fact.core.enums import OPEN_RUN_STATUSES, RunStatus
from fact.core.model_columns import utcnow
from fact.core.models import MirroredTask, Project, Run, RunOutputRow
from fact.core.pool_pause import RunPause
from fact.core.run_output_keys import PROPOSAL_KEY
from fact.core.tasks import gate_of_chat, results_chat_of
from fastapi import Request
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

LINE_CHARS = 300  # of the last message a row shows: its first lines


async def _open_runs(session: AsyncSession, projects: frozenset[int] | None, *, may_wait: bool = False) -> list[Run]:
    """
    Return the last run of each unsettled chat of `projects` (None: every project), by `fact.api.chat_rule.open_chat`.

    `may_wait`: of those, the ones that can wait on a person: their run is open, or a request of their agent's is.
    """
    query = select(Run).where(open_chat())
    if projects is not None:
        query = query.where(Run.project_id.in_(projects))
    if may_wait:
        query = query.where(or_(Run.status.in_(OPEN_RUN_STATUSES), has_request()))
    return list(await session.scalars(query))


def message_line(body: str, files: list[Any]) -> str:
    """Return a message as the lists say it: a file shown as its caption, a message of files alone as their names."""
    return with_captions(body) or file_names([ChatFile.model_validate(each) for each in files])


async def _last_messages(session: AsyncSession, runs: list[Run]) -> dict[tuple[int, str], TaskMessage]:
    """Return each chat's last message, by its run's project and task (lower case)."""
    if not runs:
        return {}
    keys = {run.task_key.lower() for run in runs}
    task = func.lower(TaskMessage.task_key)
    rank = func.row_number().over(
        partition_by=(TaskMessage.project_id, task), order_by=(TaskMessage.at.desc(), TaskMessage.id.desc())
    )
    ranked = select(TaskMessage.id.label("id"), rank.label("rank")).where(task.in_(keys), said_in_chat()).subquery()
    query = select(TaskMessage).join(ranked, and_(ranked.c.id == TaskMessage.id, ranked.c.rank == 1))
    return {(row.project_id, row.task_key.lower()): row for row in await session.scalars(query)}


async def _tasks(session: AsyncSession, runs: list[Run]) -> dict[str, MirroredTask]:
    keys = {run.task_key.lower() for run in runs}
    if not keys:
        return {}
    query = select(MirroredTask).where(func.lower(MirroredTask.key).in_(keys))
    rows = await session.scalars(query.options(undefer(MirroredTask.body)))
    return {row.key.lower(): row for row in rows}


async def _reads(session: AsyncSession, user_id: int | None, runs: list[Run]) -> dict[str, datetime]:
    if user_id is None or not runs:
        return {}
    keys = [run.task_key for run in runs]
    rows = await session.execute(
        select(ChatRead.task_key, ChatRead.read_at).where(ChatRead.user_id == user_id, ChatRead.task_key.in_(keys))
    )
    return {key.lower(): at for key, at in rows}


def _agent_spoke(run: Run, last: TaskMessage | None) -> bool:
    """Whether the agent (or fact) spoke last in the open run: the person's turn."""
    return last is not None and last.run_id == run.id and last.author_type != AuthorType.PERSON


def chat_workflow(key: str, *, fact_pr_alone: bool) -> ChatWorkflow:
    """Return what the chat of task `key` is for, a row's tag; `fact_pr_alone`: it changes `.fact/` and plans nothing."""
    if results_chat_of(key) is not None:
        return "improve"
    if gate_of_chat(key) is not None:
        return "gate"
    return "edit" if fact_pr_alone else "plan"


async def _fact_prs_alone(session: AsyncSession, runs: list[Run]) -> set[str]:
    """Return the runs whose proposal opens a `.fact/` PR and writes nothing else, no proposal's text read."""
    data = RunOutputRow.data
    lists = (func.coalesce(data[key].as_string(), "[]") == "[]" for key in ("create", "edit", "close"))
    query = select(RunOutputRow.run_id).where(
        RunOutputRow.run_id.in_([run.id for run in runs]),
        RunOutputRow.key == PROPOSAL_KEY,
        data["fact_pr"].as_string().is_not(None),
        func.coalesce(data["commit_title"].as_string(), "") == "",
        *lists,
    )
    return set(await session.scalars(query)) if runs else set()


async def _pauses(request: Request, session: AsyncSession, states: dict[str, ChatState]) -> dict[str, RunPause]:
    """Return what paused each paused run of the chats going on by themselves (`WORKING`), by run id."""
    working = [run_id for run_id, state in states.items() if state in WORKING]
    return await paused_runs(request.app.state.settings, session, Run.id.in_(working)) if working else {}


async def list_chats(request: Request, session: AsyncSession, projects: frozenset[int] | None) -> list[ChatOut]:
    """Return the unsettled chats of `projects` (None: every project), newest message first, read as the viewer."""
    runs = await _open_runs(session, projects)
    tasks = await _tasks(session, runs)
    messages = await _last_messages(session, runs)
    reader = request.state.viewer.user_id
    reads = await _reads(session, reader, runs)
    names = dict((await session.execute(select(Project.id, Project.name))).all())
    spoke = {run.id for run in runs if _agent_spoke(run, messages.get((run.project_id, run.task_key.lower())))}
    waiting = [run for run in runs if run.status != RunStatus.FINISHED and run.id in spoke]
    statuses = await read_statuses(request.app.state.temporal, session, waiting)
    asks = await open_chats(session, runs)
    states = {
        run.id: chat_state(run, statuses.get(run.id), agent_spoke=run.id in spoke, asks=run.id in asks) for run in runs
    }
    pauses, fact_prs = await _pauses(request, session, states), await _fact_prs_alone(session, runs)
    chats = []
    for run in runs:
        key = run.task_key.lower()
        last, task = messages.get((run.project_id, key)), tasks.get(key)
        at = last.at if last is not None else run.created_at
        author = AuthorType(last.author_type) if last is not None else AuthorType.PERSON
        read = reads.get(key)
        chats.append(
            ChatOut(
                key=run.task_key,
                title=task.title if task is not None and task.title else run.task_key,
                project=names.get(run.project_id, ""),
                workflow=chat_workflow(run.task_key, fact_pr_alone=run.id in fact_prs),
                state="paused" if run.id in pauses else states[run.id],
                paused=pauses.get(run.id),
                run_id=run.id,
                last_message=(
                    message_line(last.body, last.files)
                    if last is not None
                    else (task.body if task is not None else "") or ""
                )[:LINE_CHARS],
                last_author_type=author,
                last_at=at,
                unread=reader is not None and author != AuthorType.PERSON and (read is None or read < at),
            )
        )
    return sorted(chats, key=lambda chat: chat.last_at, reverse=True)


async def _agent_spoke_last(session: AsyncSession, runs: list[Run]) -> list[Run]:
    """Return the open `runs` whose task's last message is the agent's, said in that run (`_agent_spoke`), no body read."""
    if not runs:
        return []
    task = func.lower(TaskMessage.task_key)
    rank = func.row_number().over(
        partition_by=(TaskMessage.project_id, task), order_by=(TaskMessage.at.desc(), TaskMessage.id.desc())
    )
    ranked = (
        select(TaskMessage.run_id, TaskMessage.author_type, rank.label("rank"))
        .where(task.in_({run.task_key.lower() for run in runs}))
        .where(TaskMessage.project_id.in_({run.project_id for run in runs}), said_in_chat())
        .subquery()
    )
    query = select(ranked.c.run_id).where(ranked.c.rank == 1, ranked.c.author_type != AuthorType.PERSON)
    spoke = set(await session.scalars(query))
    return [run for run in runs if run.id in spoke]


async def count_your_turn(request: Request, session: AsyncSession, projects: frozenset[int] | None) -> ChatCount:
    """Count the chats `list_chats` gives as `your_turn`, reading only what tells them."""
    chats = await _open_runs(session, projects, may_wait=True)
    asks = await open_chats(session, chats)  # a draft's too
    runs = [run for run in chats if run.status in OPEN_RUN_STATUSES and run.id not in asks]
    waiting = await _agent_spoke_last(session, runs)
    statuses = await read_statuses(request.app.state.temporal, session, waiting)
    states = [chat_state(run, statuses.get(run.id), agent_spoke=True) for run in waiting]
    return ChatCount(your_turn=states.count("your_turn") + len(asks))


async def mark_read(session: AsyncSession, user_id: int, task_key: str) -> None:
    """Mark the chat of `task_key` read by the person `user_id` now; the caller commits."""
    row = await session.get(ChatRead, (user_id, task_key))
    if row is None:
        session.add(ChatRead(user_id=user_id, task_key=task_key, read_at=utcnow()))
    else:
        row.read_at = utcnow()
