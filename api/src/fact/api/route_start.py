"""
Pick a start's workflow with the project's `route` hook (`fact.api.routing`), and answer each way it can fail.

A task naming its workflow (a scheduled task, planning, AI edit, an onboarding restart) never routes: `route_start`
returns None for it. Any other start calls `route` with the task's `TaskInfo` and its trigger. When routing fails:

- nothing took the call (`RoutingError.unserved`) is no error of the project's: 409 holding nothing, saying that no
  runner of the run's pool is connected, or that those connected do not run the project's workflows. A scheduled start
  is usually held by its pool before it gets here: none connected, or the runner's own hold;
- a worker took the call and did not answer in time (`RoutingError.timeout`) is the runner's load, not the project's
  code: a scheduled start is refused (409) holding nothing, so `start_next` takes its next candidate and reads that
  call's answer on its next pass (`fact.api.kept_routes`); a person's start answers 502, holding nothing;
- any other error holds a scheduled task (`fact.api.routing_holds`, once per error) and refuses it (409), so
  `start_next` takes its next candidate; a person's start answers the error, 409, holding nothing;
- Temporal refusing the call is 502, holding nothing.
"""

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from fact.api.capacity import connected
from fact.api.kept_routes import forget, scheduled_route
from fact.api.mirror import store as mirror_store
from fact.api.routing import Routed, RoutingError, pinned, route, task_info
from fact.api.routing_holds import hold_routing_failed
from fact.api.run_start import FoundTask
from fact.api.run_start_checks import refuse_start
from fact.api.start_pools import pick_start, start_loads
from fact.core.hooks import RouteTrigger
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings
from fact.core.scheduler import PoolLoad
from fact.core.settings import Settings
from fact.core.start_queue import route_wait
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client
from temporalio.service import RPCError

log = get_logger(__name__)


class NotServedError(HTTPException):
    """409: no runner serves the project now, so nothing took its `route` call."""

    def __init__(self, detail: str) -> None:
        super().__init__(status.HTTP_409_CONFLICT, detail)


async def routed_start(  # noqa: PLR0913 - the start's facts
    settings: Settings,
    session: AsyncSession,
    client: Client,
    found: FoundTask,
    *,
    scheduled: bool,
    trigger: RouteTrigger,
    within_cap: bool,
    waiting: str | None = None,
) -> tuple[FoundTask, list[PoolLoad], Routed | None]:
    """
    Refuse a start the scheduler may no longer make, a task with an active run or no pool with a free slot; route it.

    Return the task with its workflow, the loads of the pools it may use, and what routed it (None for a task naming its
    workflow): the version the start is pinned to (`pin`), so routing and running read the same `.fact/`. `waiting`: the
    run this start completes, which is no other run of the task.
    """
    await refuse_start(settings, session, found, scheduled=scheduled, waiting=waiting)
    loads = await start_loads(session, found)
    pool, refused = pick_start(found, loads, (), within_cap=within_cap)
    if refused:  # whatever its workflow needs: it is not routed for nothing
        raise HTTPException(status.HTTP_409_CONFLICT, refused)
    routed = await route_start(settings, session, client, found, pool, scheduled=scheduled, trigger=trigger)
    return found if routed is None else replace(found, workflow=routed.workflow), loads, routed


def pin(found: FoundTask, routed: Routed | None) -> dict[str, Any]:
    """Return the start's pin to the version that routed it, as `start_workflow` takes it; empty when it was not routed."""
    return {} if routed is None else {"versioning_override": pinned(found.ref.name, routed.build_id)}


async def route_start(  # noqa: PLR0913 - the start's facts, each a keyword
    settings: Settings,
    session: AsyncSession,
    client: Client,
    found: FoundTask,
    pool: RunnerPoolSettings,
    *,
    scheduled: bool,
    trigger: RouteTrigger,
) -> Routed | None:
    """Return the workflow `route` chose and the version that answered; None for a task naming its workflow."""
    if found.workflow is not None:
        return None
    task = found.check.task
    row = await mirror_store.find(session, task.key)
    info = task_info(task, row, trigger, found.check.missing_deps)
    try:
        if scheduled and row is not None:
            routed = await scheduled_route(session, client, found.ref.name, row, info)
        else:
            routed = await route(client, found.ref.name, info)
            if row is not None:
                forget(row)  # a call a scheduled start left is older than this answer
    except RPCError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Temporal refused to route {task.key}: {exc}") from exc
    except RoutingError as exc:
        raise await _refusal(settings, session, found, pool, exc, scheduled=scheduled) from exc
    log.info("task_routed", task_key=task.key, workflow=routed.workflow, build_id=routed.build_id)
    return routed


async def _refusal(  # noqa: PLR0913 - the start's facts
    settings: Settings,
    session: AsyncSession,
    found: FoundTask,
    pool: RunnerPoolSettings,
    error: RoutingError,
    *,
    scheduled: bool,
) -> HTTPException:
    """Hold a scheduled task for its routing error, unless the runner was only slow; the answer to give the start."""
    key = found.check.task.key
    if error.unserved:
        detail = await _unserved(session, found, pool)
        log.warning("project_not_served", task_key=key, project=found.ref.name, pool=pool.name, detail=detail)
        return NotServedError(detail)
    if error.timeout:  # a worker took it: the runner's load, as the check already saw the hook answer
        log.warning("route_slow", task_key=key, project=found.ref.name, error=error.message, scheduled=scheduled)
        why = route_wait(error.kept.called_at) if error.kept is not None else error.message
        detail = f"{key} did not start: {why}"
        return HTTPException(status.HTTP_409_CONFLICT if scheduled else status.HTTP_502_BAD_GATEWAY, detail)
    log.warning("routing_failed", task_key=key, project=found.ref.name, error=error.message, scheduled=scheduled)
    detail = f"routing failed: {error.message}"
    if scheduled:
        await hold_routing_failed(settings, session, found.ref, key, error)
        return HTTPException(status.HTTP_409_CONFLICT, f"{key} is held: {detail}")
    return HTTPException(status.HTTP_409_CONFLICT, detail)


async def _unserved(session: AsyncSession, found: FoundTask, pool: RunnerPoolSettings) -> str:
    """Say why nothing took the project's `route` call, from the runners connected to the run's pool."""
    key, project = found.check.task.key, found.ref.name
    if pool.runner_workflow is not None:  # not this pool's runners: another's
        return f"{key} did not start: nothing is running the {project} project right now. Try again in a few minutes."
    runners = (await connected(session, datetime.now(UTC))).get(pool.name, [])
    if not runners:
        return f"{key} did not start: no runner is connected to pool {pool.name}. Connect one, then start it again."
    if holds := [f"Runner {r.machine_id}: {r.hold}." for r in runners if r.hold]:
        return f"{key} did not start: no runner is ready for the {project} project. {' '.join(holds)}"
    names = ", ".join(r.machine_id for r in runners)
    return (
        f"{key} did not start: no runner is ready for the {project} project. Connected, but not running it: {names}."
        " Try again in a few minutes. If it still fails, the runner's log on that machine says why."
    )
