"""
The task a start runs (`fact.api.start_task`): found in its source, refused when no run of it may start.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from fact.api.counted_runs import last_planning_run
from fact.api.planning_sessions import proposal_state
from fact.api.projects import registered
from fact.api.run_now_rule import (
    closed_refusal,
    gated_refusal,
    never_run_refusal,
    own_refusal,
    untrusted_refusal,
    waiting_refusal,
)
from fact.api.run_start import FoundTask, StartError, admitted_workspace
from fact.api.run_start_checks import _planning
from fact.api.run_start_internal import find_internal
from fact.api.run_start_search import find_task
from fact.api.task_ref import TaskReadError
from fact.core.config_files import ConfigError
from fact.core.enums import RunStatus
from fact.core.generations import refused_incompatible
from fact.core.project_config import incompatible
from fact.core.run_output_keys import DISCARDED
from fact.core.settings import Settings
from fact.core.tasks import is_chat_task, is_internal
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from fact.api.start_task import RunStart


async def find_to_start(
    settings: Settings, session: AsyncSession, body: RunStart, *, plan: bool = False, run_now: bool = False
) -> FoundTask:
    """
    Find the task to start; refuse (409) one no run of may start now, whoever starts it.

    A closed task takes none but the next session (`plan`) of a chat it has.

    `run_now`: a person's Run now, which the task itself may refuse too (`fact.api.run_now_rule.own_refusal`).
    """
    try:
        if is_internal(body.task_key):  # the project an onboarding task sets up is onboarding
            projects = await registered(session, onboarding=True)
            found = await find_internal(settings, session, projects, body.task_key, body.project, plan=plan)
        else:
            projects = await registered(session)
            found = await find_task(settings, session, projects, body.task_key, body.project, trust=not plan)
    except StartError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    except ConfigError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except TaskReadError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    found = await admitted_workspace(session, found)
    # the worker refuses the project's version (by its home's config, or as its newest generation reported): its run
    # would never start; a built-in workflow's runs on fact's own code, served whatever the project's `.fact/`
    mismatch = None if found.built_in else incompatible(found.config)
    refused = None if found.built_in else refused_incompatible(settings.data_dir, found.ref.name)
    if reason := str(mismatch) if mismatch else refused:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{reason}: no run of it starts")
    # every start, scheduled or manual: the mirror may predate the close
    if found.check.closed and not (plan and await _chat_goes_on(session, body.task_key)):
        raise HTTPException(status.HTTP_409_CONFLICT, closed_refusal(body.task_key))
    task = found.check.task
    if run_now and (reason := own_refusal(task.key, task.labels, closed=False)):
        raise HTTPException(status.HTTP_409_CONFLICT, reason)
    if (untrusted := found.check.untrusted) is not None:  # every start but a planning session's
        detail = {"message": untrusted_refusal(body.task_key, untrusted), "untrusted": untrusted.how}
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    if not body.override_deps:
        _refuse_blocked(body.task_key, found)
    return found


async def _chat_goes_on(session: AsyncSession, key: str) -> bool:
    """Whether a chat on the closed task `key` goes on with one it has: one that ended and was not discarded."""
    if is_chat_task(key):  # its closing ends it: Continue opens the task again, or starts another
        return False
    last = await last_planning_run(session, key)
    return (
        last is not None and last.status == RunStatus.FINISHED and await proposal_state(session, last.id) != DISCARDED
    )


def _refuse_blocked(key: str, found: FoundTask) -> None:
    """Refuse (409) a task under an ancestor not marked ready, or with a dependency not done."""
    if ancestor := found.check.gated_by:
        detail = {"message": gated_refusal(key, ancestor), "not_ready_ancestor": ancestor}
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    missing, hidden = found.check.missing_deps, found.check.waits_on_hidden
    if missing or hidden:
        detail = {"message": waiting_refusal(key, missing, hidden=hidden), "missing_deps": missing}
        raise HTTPException(status.HTTP_409_CONFLICT, detail)


async def task_to_start(  # noqa: PLR0913 - the start's options, each a keyword
    settings: Settings,
    session: AsyncSession,
    body: RunStart,
    *,
    plan: bool,
    workflow: str | None,
    run_now: bool = False,
) -> FoundTask:
    """Find the task, with the workflow it names (`workflow`, planning's); a session task runs only its planning."""
    found = await find_to_start(settings, session, body, plan=plan, run_now=run_now)
    if workflow is not None:
        found = replace(found, workflow=workflow)
    if plan:  # only Chat (`plan`) starts on a session task, a gate's chat or a human task
        return _planning(found)
    if reason := never_run_refusal(found.check.task.key, found.check.task.labels):
        raise HTTPException(status.HTTP_409_CONFLICT, reason)
    return found
