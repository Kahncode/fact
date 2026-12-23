"""
The task a start runs (`fact.api.routers.run_start`): found in its source, refused when no run of it may start.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from fact.api.projects import registered
from fact.api.run_start import FoundTask, StartError, admitted_workspace
from fact.api.run_start_checks import _planning
from fact.api.run_start_internal import find_internal
from fact.api.run_start_search import find_task
from fact.api.task_ref import TaskReadError
from fact.core.config_files import ConfigError
from fact.core.generations import refused_incompatible
from fact.core.project_config import incompatible
from fact.core.settings import Settings
from fact.core.tasks import is_gate_chat_task, is_internal, is_session_task
from fact.core.tasks.github_fields import is_human_task
from fact.core.tasks.issue_trust import describe
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from fact.api.routers.run_start import RunStart


async def find_to_start(settings: Settings, session: AsyncSession, body: RunStart, *, plan: bool = False) -> FoundTask:
    """Find the task to start; refuse (409) one no run of may start now, whoever starts it."""
    try:
        if is_internal(body.task_key):  # the project an onboarding task sets up is onboarding
            projects = await registered(session, onboarding=True)
            found = await find_internal(settings, session, projects, body.task_key, body.project)
        else:
            projects = await registered(session)
            found = await find_task(settings, projects, body.task_key, body.project, trust=not plan)
    except StartError as exc:
        raise HTTPException(exc.status, exc.detail) from exc
    except ConfigError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except TaskReadError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    found = await admitted_workspace(session, found)
    # the worker refuses the project's version (by the API's checkout, or as its newest generation reported): its run
    # would never start; a built-in workflow's runs on fact's own code, served whatever the project's `.fact/`
    mismatch = None if found.built_in else incompatible(found.config)
    refused = None if found.built_in else refused_incompatible(settings.data_dir, found.ref.name)
    if reason := str(mismatch) if mismatch else refused:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{reason}: no run of it starts")
    if found.check.closed:  # every start, scheduled or manual: the mirror may predate the close
        raise HTTPException(status.HTTP_409_CONFLICT, f"{body.task_key} is closed: reopen it to run it again")
    if (untrusted := found.check.untrusted) is not None:  # every start but a planning session's
        detail = {"message": f"fact will not run {body.task_key}: {describe(untrusted)}", "untrusted": untrusted.how}
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    ancestor = found.check.gated_by
    if ancestor and not body.override_deps:
        message = f"{body.task_key} is under {ancestor}, which is not marked ready"
        raise HTTPException(status.HTTP_409_CONFLICT, {"message": message, "not_ready_ancestor": ancestor})
    missing = found.check.missing_deps
    if missing and not body.override_deps:
        detail = {"message": f"{body.task_key} has unfinished dependencies", "missing_deps": missing}
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    return found


async def task_to_start(
    settings: Settings, session: AsyncSession, body: RunStart, *, plan: bool, workflow: str | None
) -> FoundTask:
    """Find the task, with the workflow it names (`workflow`, planning's); a session task runs only its planning."""
    found = await find_to_start(settings, session, body, plan=plan)
    if workflow is not None:
        found = replace(found, workflow=workflow)
    if plan:
        return _planning(found)
    if is_session_task(found.check.task.key):
        detail = f"{found.check.task.key} is a planning session: it only runs its planning (Plan on its page)"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    if is_gate_chat_task(found.check.task.key):
        detail = f"{found.check.task.key} is a gate's chat: Chat on its gate's card opens it"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    if is_human_task(found.check.task.labels):  # only Chat (`plan`) starts on it
        detail = f"{found.check.task.key} is a task for a person (type:human): fact never runs it, Done closes it"
        raise HTTPException(status.HTTP_409_CONFLICT, detail)
    return found
