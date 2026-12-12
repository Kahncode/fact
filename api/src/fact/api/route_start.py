"""
Pick a start's workflow with the project's `route` hook (`fact.api.routing`), and answer each way it can fail.

A task naming its workflow (a scheduled task, planning, AI edit, an onboarding restart) never routes: `route_start`
returns None for it. Any other start calls `route` with the task's `TaskInfo` and its trigger. When routing fails:

- no runner of the run's pool connected, while `route` did not answer, is no error of the project's: 409 naming the
  pool, holding nothing (a scheduled start is held by the pool's own none-connected hold before it gets here);
- a scheduled start holds the task (`fact.api.routing_holds`, once per error) and is refused (409), so `start_next`
  takes its next candidate;
- a person's start answers the error, 409, or 502 for a timeout, holding nothing;
- Temporal refusing the call is 502, holding nothing.
"""

from datetime import UTC, datetime

from fact.api.capacity import connected
from fact.api.mirror import store as mirror_store
from fact.api.routing import Routed, RoutingError, route, task_info
from fact.api.routing_holds import hold_routing_failed
from fact.api.run_start import FoundTask
from fact.core.hooks import RouteTrigger
from fact.core.logging import get_logger
from fact.core.pools import RunnerPoolSettings
from fact.core.settings import Settings
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client
from temporalio.service import RPCError

log = get_logger(__name__)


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
    info = task_info(task, await mirror_store.find(session, task.key), trigger, found.check.missing_deps)
    try:
        routed = await route(client, found.ref.name, info)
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
    """Hold a scheduled task for its routing error; the answer to give the start."""
    key = found.check.task.key
    if error.timeout and await _none_connected(session, pool):
        detail = f"no runner of pool {pool.name} is connected: connect one to start {key}"
        return HTTPException(status.HTTP_409_CONFLICT, detail)
    log.warning("routing_failed", task_key=key, project=found.ref.name, error=error.message, scheduled=scheduled)
    detail = f"routing failed: {error.message}"
    if scheduled:
        await hold_routing_failed(settings, session, found.ref, key, error)
        return HTTPException(status.HTTP_409_CONFLICT, f"{key} is held: {detail}")
    return HTTPException(status.HTTP_502_BAD_GATEWAY if error.timeout else status.HTTP_409_CONFLICT, detail)


async def _none_connected(session: AsyncSession, pool: RunnerPoolSettings) -> bool:
    """Whether the pool has runners waiting for work and none is connected (a `github` pool has none to wait)."""
    if pool.runner_workflow is not None:
        return False
    return not (await connected(session, datetime.now(UTC))).get(pool.name)
