"""What a start checks before it runs a task (`fact.api.routers.run_start`): the scheduler's refusals, the workflow, the pool."""

from dataclasses import replace

from fact.api.failure_cap import held_runs
from fact.api.open_chats import open_chat
from fact.api.pools import pool_load
from fact.api.projects import is_paused
from fact.api.run_counts import run_histories
from fact.api.run_start import FoundTask
from fact.api.task_ref import TaskReadError
from fact.api.task_sources import key_source
from fact.core.config_files import ConfigError
from fact.core.holds import NEEDS_HUMAN, RELEASE_HINT
from fact.core.logging import get_logger
from fact.core.project_config import project_pool
from fact.core.run_history import newest_counted, run_history_hold
from fact.core.settings import Settings
from fact.core.tasks import is_gate_chat_task, is_session_task
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def scheduler_refusal(session: AsyncSession, settings: Settings, found: FoundTask) -> str:
    """
    Why the scheduler may no longer start this task; "" if it may.

    Its project paused, a scheduled task not due, a task carrying `fact:needs-human`, a run in progress, a chat open on
    it (`fact.api.open_chats`), the failure cap, or the runner pool it names at its `max_concurrent_runs` (the active runs of every
    project on it), or a pool the factory settings do not define: the API stays the authority even when the mirror is
    stale.
    """
    key = found.check.task.key
    if await is_paused(session, found.ref.name):
        return f"project {found.ref.name} is paused: resume it, or start {key} with Run now on its Tasks page"
    if found.scheduled and found.due_since is None:
        return f"{key} is not due: it starts at its next fire, or with Run now on its Tasks page"
    if found.check.task.needs_human:
        return f"{key} carries `{NEEDS_HUMAN}`: {RELEASE_HINT}"
    return await _history_refusal(session, settings, key, found) or await _pool_full(session, settings, found)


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


async def _pool_full(session: AsyncSession, settings: Settings, found: FoundTask) -> str:
    """Why the project's runner pool takes no scheduled start: at its cap."""
    pool = project_pool(found.ref.name, found.config)
    if await pool_load(settings, session, pool.name) >= pool.max_concurrent_runs:
        return f"runner pool {pool.name} max_concurrent_runs {pool.max_concurrent_runs} reached"
    return ""


async def _release(settings: Settings, session: AsyncSession, found: FoundTask) -> None:
    """Remove `fact:needs-human` from a task a person starts (Run now), so its hold is lifted first."""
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
    runs the built-in `chat`.
    """
    key = found.check.task.key
    if found.workflow is not None and (is_session_task(key) or is_gate_chat_task(key)):
        return found
    workflow = found.config.workflows.plan
    if workflow is None:
        detail = f"Project {found.ref.name} names no planning workflow: set `workflows.plan` in its .fact/project.yaml"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail)
    return replace(found, workflow=workflow, planning=True)


def builtin_pool(found: FoundTask) -> None:
    """
    Refuse (409) a built-in workflow's start on a project whose pool cannot run it: a `github` one.

    A `github` pool's job loads the project's own version alone, never fact's built-in workflows.
    """
    if not found.built_in:
        return
    pool = project_pool(found.ref.name, found.config)
    if pool.runner_workflow is not None:
        detail = f"project {found.ref.name} runs on the `{pool.type}` pool {pool.name}, where fact's built-in workflows cannot run yet"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
