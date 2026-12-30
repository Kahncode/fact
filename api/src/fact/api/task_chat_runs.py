"""
A task's newest run when it is a chat's (trigger `plan`): whether that chat is open, and why the task is held.

The Tasks page's detail line reads them (`docs/spec/ui-tasks.md`).

A chat never releases a hold, so a held task's newest run is often a chat a person left: discarded, committed, or
never written in. The Tasks page says a chat is open on it only while that planning run goes or holds a draft (a message
said in it, not committed, not discarded: `fact.api.open_chats.chat_runs`), shown as `TaskRun.chat_open`; otherwise it
falls back to the reason the hold had before the chat, from the task's newest run that is not a chat's
(`TaskOut.last_work_run`). Both are read only for the tasks whose newest run is a chat's.
"""

from collections.abc import Collection, Sequence

from fact.api.open_chats import chat_runs
from fact.api.run_outputs import outputs_by_run
from fact.api.run_rows import prs_of
from fact.api.run_schemas import OutputOut
from fact.api.task_run_waits import RunWhere
from fact.api.task_schemas import TaskRun
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.models import Project, Run
from fact.core.pool_pause import RunPause
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


def task_run(
    run: Run,
    outputs: dict[str, list[OutputOut]],
    waits: dict[str, RunWhere],
    chats: Collection[str] = (),
    paused: RunPause | None = None,
) -> TaskRun:
    """Show the run as a task's row does: its change set's PRs, the stage it is at, what it waits for or paused it, its chat open."""
    chat_open = run.id in chats if run.trigger == RunTrigger.PLAN else None
    update = {"prs": prs_of(outputs.get(run.id, []), None), "chat_open": chat_open, "paused": paused}
    return TaskRun.model_validate(run).model_copy(update=update | dict(waits.get(run.id, {})))


async def open_chat_runs(session: AsyncSession, runs: Sequence[Run]) -> set[str]:
    """Return those of `runs` that are a chat still open: a planning run going, or one holding a draft."""
    plans = [r for r in runs if r.trigger == RunTrigger.PLAN]
    going = {r.id for r in plans if r.status != RunStatus.FINISHED}
    drafts = await chat_runs(session, [r.id for r in plans if r.outcome != RunOutcome.SUCCEEDED])
    return going | drafts


async def last_work_runs(session: AsyncSession, project: str, newest: Sequence[Run]) -> dict[str, TaskRun]:
    """Return, by lower-cased task key, the newest run that is not a chat's of each task whose newest run is one."""
    keys = sorted({r.task_key for r in newest if r.trigger == RunTrigger.PLAN})
    if not keys:
        return {}
    scope = (Project.name == project, Run.task_key.in_(keys), Run.trigger != RunTrigger.PLAN)
    latest = (
        select(Run.task_key, func.max(Run.created_at).label("at"))
        .join(Project, Project.id == Run.project_id)
        .where(*scope)
        .group_by(Run.task_key)
        .subquery()
    )
    query = (
        select(Run)
        .join(Project, Project.id == Run.project_id)
        .join(latest, (latest.c.task_key == Run.task_key) & (latest.c.at == Run.created_at))
        .where(*scope)
        .order_by(Run.created_at, Run.id)
    )
    found = (await session.scalars(query)).all()
    outputs = await outputs_by_run(session, [r.id for r in found])
    return {r.task_key.lower(): task_run(r, outputs, {}) for r in found}
