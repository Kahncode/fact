"""
A project's Temporal namespace (`fact.core.temporal_namespaces`): registered with its project, removed with it.

Registering a project (`POST /api/v1/projects`), activating it and issuing its runner a Temporal JWT
(`fact.api.routers.temporal_tokens`) register its namespace with the factory's retention (`temporal.retention_days`),
idempotently: one that exists is left as it is. The API registers every active project's as it starts too
(`register_active`), so an emptied Temporal gets them back. Each is best effort, since Temporal may be down while the
API is not; a runner asks for a JWT at every start and refresh, so a project never stays without one. Deleting a project
(refused while a run of it is open) removes its namespace, its Schedules with it, after the response.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta

from fact.api.temporal import TemporalConnection
from fact.core.enums import ProjectStatus
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from google.protobuf.duration_pb2 import Duration
from sqlalchemy import select
from starlette.datastructures import State
from temporalio.api.operatorservice.v1 import DeleteNamespaceRequest
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, RegisterNamespaceRequest
from temporalio.service import RPCError, RPCStatusCode

log = get_logger(__name__)

START_RETRIES_S = (5.0, 15.0, 60.0)  # waited between the start's tries at the namespaces Temporal did not register


async def register_namespace(connection: TemporalConnection, settings: Settings, project: str) -> bool:
    """Register `project`'s namespace unless it exists; True when this call created it. Raises what Temporal raises."""
    client = await connection.client()
    namespace = project_namespace(project)
    try:
        await client.workflow_service.describe_namespace(DescribeNamespaceRequest(namespace=namespace))
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
    else:
        return False
    retention = Duration()
    retention.FromTimedelta(timedelta(days=settings.temporal.retention_days))
    request = RegisterNamespaceRequest(namespace=namespace, workflow_execution_retention_period=retention)
    try:
        await client.workflow_service.register_namespace(request)
    except RPCError as exc:
        if exc.status == RPCStatusCode.ALREADY_EXISTS:  # registered meanwhile (a runner without a JWT, another request)
            return False
        raise
    log.info("temporal_namespace_registered", project=project, namespace=namespace)
    return True


async def ensure_namespace(connection: TemporalConnection, settings: Settings, project: str) -> bool:
    """Register `project`'s namespace, best effort: a failure is logged (the next JWT issued tries again) and False."""
    try:
        await register_namespace(connection, settings, project)
    except Exception as exc:  # noqa: BLE001 - best effort: tried again at the next JWT
        log.warning("temporal_namespace_not_registered", project=project, error=str(exc) or type(exc).__name__)
        return False
    return True


async def register_active(
    state: State,
    retries: Sequence[float] = START_RETRIES_S,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Register every active project's namespace as the API starts, trying again those Temporal did not register."""
    async with state.sessions() as session:
        query = select(Project.name).where(Project.status == ProjectStatus.ACTIVE).order_by(Project.name)
        missing = list(await session.scalars(query))
    for wait in (*retries, None):
        missing = [name for name in missing if not await ensure_namespace(state.temporal, state.settings, name)]
        if not missing or wait is None:
            return
        await sleep(wait)


async def delete_namespace(connection: TemporalConnection, project: str) -> None:
    """Delete `project`'s namespace (its project is gone, no run of it open), best effort; a missing one is fine."""
    namespace = project_namespace(project)
    try:
        client = await connection.client()
        await client.operator_service.delete_namespace(DeleteNamespaceRequest(namespace=namespace))
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            log.warning("temporal_namespace_not_deleted", project=project, error=str(exc))
        return
    except (RuntimeError, OSError) as exc:
        log.warning("temporal_namespace_not_deleted", project=project, error=str(exc) or type(exc).__name__)
        return
    log.info("temporal_namespace_deleted", project=project, namespace=namespace)
