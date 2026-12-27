"""What a start checks before it runs a task (`fact.api.routers.run_start`): the scheduler's refusals and the workflow."""

from dataclasses import replace

from fact.api.failure_cap import held_runs
from fact.api.open_chats import open_chat
from fact.api.projects import is_paused
from fact.api.run_counts import run_histories
from fact.api.run_start import FoundTask, active_run_id
from fact.api.task_ref import TaskReadError
from fact.api.task_sources import key_source
from fact.core.config_files import ConfigError
from fact.core.holds import NEEDS_HUMAN, RELEASE_HINT
from fact.core.logging import get_logger
from fact.core.models import Run
from fact.core.run_history import newest_counted, run_history_hold
from fact.core.settings import Settings
from fact.core.tasks import is_gate_chat_task, is_results_chat_task, is_session_task
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def refuse_start(
    settings: Settings, session: AsyncSession, found: FoundTask, *, scheduled: bool, waiting: str | None = None
) -> None:
    """Refuse (409) a start the scheduler may no longer make, or a task with an active run (another than `waiting`)."""
    if scheduled and (refusal := await scheduler_refusal(session, settings, found)):
        raise HTTPException(status.HTTP_409_CONFLICT, refusal)
    await refuse_active(session, found, waiting=waiting)


async def refuse_active(session: AsyncSession, found: FoundTask, *, waiting: str | None = None) -> None:
    """Refuse (409) a start of a task with an active run, naming it, unless it is `waiting`, the one the start completes."""
    active = await active_run_id(session, found.ref.name, found.check.task.key)
    if active is not None and active != waiting:
        detail = f"{found.check.task.key} already has an active run: {active} (stop it first, on its run page)"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)


async def refuse_dry_restart(session: AsyncSession, restart_of: str | None) -> None:
    """Refuse (409) to start a dry run again: a restart is a live run, which may push and open a PR."""
    if restart_of is not None and await session.scalar(select(Run.dry).where(Run.id == restart_of)):
        detail = f"{restart_of} is a dry run: it is never started again"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)


async def scheduler_refusal(session: AsyncSession, settings: Settings, found: FoundTask) -> str:
    """
    Why the scheduler may no longer start this task; "" if it may.

    Its project paused, a scheduled task not due, a task carrying `fact:needs-human`, a run in progress, a chat open on
    it (`fact.api.open_chats`) or the failure cap: the API stays the authority even when the mirror is stale. Whether a
    pool takes it is its pick's (`fact.api.start_pools`).
    """
    key = found.check.task.key
    if await is_paused(session, found.ref.name):
        return f"project {found.ref.name} is paused: resume it, or start {key} with Run now on its Tasks page"
    if found.scheduled and found.due_since is None:
        return f"{key} is not due: it starts at its next fire, or with Run now on its Tasks page"
    if found.check.task.needs_human:
        return f"{key} carries `{NEEDS_HUMAN}`: {RELEASE_HINT}"
    return await _history_refusal(session, settings, key, found)


async def _history_refusal(session: AsyncSession, settings: Settings, key: str, found: FoundTask) -> str:
    """Why the task's runs keep the scheduler from starting it: one in progress, a chat open, the failure cap."""
    history = (await run_histories(session, found.ref.name, key)).get((found.ref.name, key), [])
    offered, failed, hold = run_history_hold(history, settings.concurrency.max_failed_runs)
    if not offered:
        return f"{key} already has a run"
    if await open_chat(session, history):
        return f"{key} has a chat open on it: settle or discard the chat, or start it with Run now on its Tasks page"
    last = newest_counted(history)
    if hold and last and last.run_id not in await held_runs(session, [last.run_id]):
        return f"{key} failed {failed} runs in a row: start it with Run now on its Tasks page"  # unless a person removed its label
    return ""


async def release_for_restart(settings: Settings, session: AsyncSession, found: FoundTask) -> None:
    """
    Remove `fact:needs-human` from a task fact starts again: the stop of its run added the hold (`restart_of`).

    A person's start never does: it is refused on a held task (`fact.api.run_now_rule`).
    """
    key = found.check.task.key
    try:
        async with key_source(settings, session, found.ref, key) as source:
            if source is not None:
                await source.set_labels(key, add=[], remove=[NEEDS_HUMAN])
        await session.commit()  # an internal task's label is on its row
    except (ConfigError, TaskReadError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"cannot remove {NEEDS_HUMAN} from {key}: {exc}") from exc
    log.info("task_released", task_key=key)


def _planning(found: FoundTask) -> FoundTask:
    """
    Return the task to run with the project's planning workflow, on a branch of its own; 422 when the project names none.

    A session task naming its own workflow (an AI edit's, the built-in `edit`) runs that one, as a gate's chat task
    runs the built-in `chat`, a results chat's the built-in `results`.
    """
    key = found.check.task.key
    if found.workflow is not None and (is_session_task(key) or is_gate_chat_task(key) or is_results_chat_task(key)):
        return found
    workflow = found.config.workflows.plan
    if workflow is None:
        detail = f"Project {found.ref.name} names no planning workflow: set `workflows.plan` in its .fact/project.yaml"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    return replace(found, workflow=workflow, planning=True)
