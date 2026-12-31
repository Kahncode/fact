"""
Chats' History (`docs/spec/chat-history.md`): the chats that ended, newest ended first, how each did, and their search.

A row is a task whose chats are all settled, by the last session run of its newest chat that was not discarded
(`fact.api.chat_rule.ended_chat`, the other side of the Chats list's rule), whatever ran on the task since. SQL picks,
orders and cuts a page of them; what a row says is then read for that page alone.

A page starts after the last row of the one before (`after`, its run), by when that session ended, so a chat that ends
while the person scrolls shifts nothing.
"""

from datetime import datetime
from typing import Any

from fact.api.chat_history_search import Titled, matches, passages, words_of
from fact.api.chat_rule import ended_chat, same_task
from fact.api.chat_schemas import ChatHistoryPage, ChatOutcome, EndedChatOut
from fact.api.chats import LINE_CHARS, chat_workflow, message_line
from fact.core.chat_files import with_captions
from fact.core.conversation_models import TaskMessage
from fact.core.enums import ChangeSetState, RunOutcome, RunTrigger
from fact.core.models import MirroredTask, Project, Run, RunOutputRow
from fact.core.results_endings import ENDING_KEY
from fact.core.run_output_keys import ANSWERED, CHANGE_SET_KEY, PROPOSAL_KEY, TASKS_KEY
from fact.core.tasks import opens_own_pr
from fastapi import HTTPException, status
from sqlalchemy import Row, case, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

RAW_CHARS = 4 * LINE_CHARS  # of a last message read, before its files are shown as their captions
PR_OUTCOMES: dict[str, ChatOutcome] = {ChangeSetState.MERGED: "pr_merged", ChangeSetState.CLOSED: "pr_closed"}

TITLE = func.coalesce(func.nullif(MirroredTask.title, ""), Run.task_key)
# a run that ended, its chat's: id, project_id, project, key, title, outcome, ended_at, first
HistoryRow = Row[str, int, str, str, Any, str | None, datetime | None, Any]
# an output of a chat's session runs: the chat, the run, its key, state and data (None for a proposal's)
EndOutput = Row[str, str, str, str | None, Any]


async def chat_history(
    session: AsyncSession, projects: frozenset[int] | None, *, q: str = "", limit: int, after: str | None = None
) -> ChatHistoryPage:
    """Return a page of the ended chats of `projects` (None: every project) that hold every word of `q`."""
    words = words_of(q)
    rows = await _rows(session, projects, words, limit + 1, after)
    shown = rows[:limit]
    runs = [row.id for row in shown]
    ends = await _ends(session, runs)
    said = await _last_said(session, runs)
    found = await passages(session, [Titled(row.project_id, row.key, row.title) for row in shown], words)
    chats = []
    for row in shown:
        outcome, count = _outcome(row, ends.get(row.id, []))
        chats.append(
            EndedChatOut(
                key=row.key,
                title=row.title,
                project=row.project,
                workflow=chat_workflow(row.key, fact_pr_alone=outcome in PR_OUTCOMES.values()),
                run_id=row.id,
                outcome=outcome,
                count=count,
                last_message=said.get(row.id, with_captions(row.first or ""))[:LINE_CHARS],
                passage=found.get((row.project_id, row.key.lower())),
                ended_at=row.ended_at,
            )
        )
    return ChatHistoryPage(chats=chats, more=len(rows) > limit)


async def _rows(
    session: AsyncSession, projects: frozenset[int] | None, words: list[str], limit: int, after: str | None
) -> list[HistoryRow]:
    first = func.substr(MirroredTask.body, 1, RAW_CHARS)
    query = (
        select(
            Run.id,
            Run.project_id,
            Project.name.label("project"),
            Run.task_key.label("key"),
            TITLE.label("title"),
            Run.outcome,
            Run.ended_at,
            first.label("first"),
        )
        .join(Project, Project.id == Run.project_id)
        .outerjoin(MirroredTask, func.lower(MirroredTask.key) == func.lower(Run.task_key))
        .where(ended_chat())
        .order_by(Run.ended_at.desc(), Run.id.desc())
        .limit(limit)
    )
    if projects is not None:
        query = query.where(Run.project_id.in_(projects))
    if words:
        query = query.where(matches(TITLE, words))
    if after is not None:
        last = await session.get(Run, after)
        if last is None or last.ended_at is None or (projects is not None and last.project_id not in projects):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"No chat of this history ended with run {after}")
        query = query.where(tuple_(Run.ended_at, Run.id) < (last.ended_at, last.id))
    return list(await session.execute(query))


async def _ends(session: AsyncSession, runs: list[str]) -> dict[str, list[EndOutput]]:
    """
    Return, by chat, the outputs of its task's session runs that say how it ended, the newest first.

    Every session run's, as the PR of a chat on results is an earlier run's when a message was sent on it. A proposal's data is
    not read: only its state counts.
    """
    if not runs:
        return {}
    chat = aliased(Run)
    kept = (TASKS_KEY, ENDING_KEY, CHANGE_SET_KEY, PROPOSAL_KEY)
    query = (
        select(
            chat.id.label("chat"),
            RunOutputRow.run_id,
            RunOutputRow.key,
            RunOutputRow.state,
            case((RunOutputRow.key != PROPOSAL_KEY, RunOutputRow.data)).label("data"),
        )
        .join(Run, same_task(Run, chat))
        .join(RunOutputRow, RunOutputRow.run_id == Run.id)
        .where(chat.id.in_(runs), Run.trigger == RunTrigger.PLAN, RunOutputRow.key.in_(kept))
        .order_by(RunOutputRow.updated_at.desc(), RunOutputRow.id.desc())
    )
    found: dict[str, list[EndOutput]] = {}
    for output in await session.execute(query):
        found.setdefault(output.chat, []).append(output)
    return found


def _committed(mine: dict[str, EndOutput]) -> tuple[ChatOutcome, int | None]:
    """Return how a committed chat ended, by its run's outputs: what its plan wrote, else its `.fact/` PR alone."""
    if CHANGE_SET_KEY in mine and TASKS_KEY not in mine:
        return PR_OUTCOMES.get(mine[CHANGE_SET_KEY].state or "", "closed"), None
    tasks = mine[TASKS_KEY].data if TASKS_KEY in mine else {}
    if created := len(set(tasks.get("created", {}).values())):
        return "planned", created
    edited = len(set(tasks.get("edited", [])))
    return ("updated", edited) if edited else ("committed", None)


def _outcome(row: HistoryRow, outputs: list[EndOutput]) -> tuple[ChatOutcome, int | None]:
    """Return how the chat ended and how many tasks its plan wrote (`docs/spec/chat-history.md`, The list)."""
    if opens_own_pr(row.key):
        if any(output.key == ENDING_KEY and output.data.get("runs") for output in outputs):
            return "runs_started", None
        change_set = next((output.state for output in outputs if output.key == CHANGE_SET_KEY), None)
        return PR_OUTCOMES.get(change_set or "", "closed"), None
    mine = {output.key: output for output in outputs if output.run_id == row.id}
    if row.outcome == RunOutcome.SUCCEEDED:
        return _committed(mine)
    if PROPOSAL_KEY in mine and mine[PROPOSAL_KEY].state == ANSWERED:
        return "answered", None
    return "closed", None


async def _last_said(session: AsyncSession, runs: list[str]) -> dict[str, str]:
    """Return the start of each chat's last message (its files' names when it has no text), said in its last session run or one before it."""
    if not runs:
        return {}
    chat = aliased(Run)
    last = (
        select(TaskMessage.id)
        .join(Run, Run.id == TaskMessage.run_id)
        .where(same_task(Run, chat), Run.trigger == RunTrigger.PLAN, Run.created_at <= chat.created_at)
        .order_by(TaskMessage.at.desc(), TaskMessage.id.desc())
        .limit(1)
        .correlate(chat)
        .scalar_subquery()
    )
    query = (
        select(chat.id, func.substr(TaskMessage.body, 1, RAW_CHARS), TaskMessage.files)
        .join(TaskMessage, TaskMessage.id == last)
        .where(chat.id.in_(runs))
    )
    return {run_id: message_line(text, files) for run_id, text, files in await session.execute(query)}
