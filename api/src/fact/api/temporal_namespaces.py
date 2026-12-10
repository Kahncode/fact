"""
A project's Temporal namespace (`fact.core.temporal_namespaces`): registered with its project, removed with it.

Registering a project (`POST /api/v1/projects`) and activating it register its namespace with the retention of the
factory's own (`temporal.retention_days`), idempotently: one that exists is left as it is. Both are best effort, since
Temporal may be down while the API is not; the control worker registers the namespace of each project it serves too
(`fact.worker.namespaces`), so a project never runs without one. Deleting a project (refused while a run of it is open)
removes its namespace with its schedules, after the response. The factory's own namespace is never touched here.
"""

from datetime import timedelta

from fact.api.temporal import TemporalConnection
from fact.core.factory_project import is_factory
from fact.core.logging import get_logger
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from google.protobuf.duration_pb2 import Duration
from temporalio.api.operatorservice.v1 import DeleteNamespaceRequest
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, RegisterNamespaceRequest
from temporalio.service import RPCError, RPCStatusCode

log = get_logger(__name__)


async def register_namespace(connection: TemporalConnection, settings: Settings, project: str) -> bool:
    """Register `project`'s namespace unless it exists; True when this call created it. Raises what Temporal raises."""
    if is_factory(project):  # the factory's namespace is the server's own (`deploy/temporal/start.py`, `fact dev`)
        return False
    client = await connection.client()
    namespace = project_namespace(settings.temporal, project)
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
        if exc.status == RPCStatusCode.ALREADY_EXISTS:  # registered meanwhile (the control worker, another request)
            return False
        raise
    log.info("temporal_namespace_registered", project=project, namespace=namespace)
    return True


async def ensure_namespace(connection: TemporalConnection, settings: Settings, project: str) -> None:
    """Register `project`'s namespace, best effort: a failure is logged (the control worker registers it too)."""
    try:
        await register_namespace(connection, settings, project)
    except Exception as exc:  # noqa: BLE001 - best effort: the control worker registers it before serving the project
        log.warning("temporal_namespace_not_registered", project=project, error=str(exc) or type(exc).__name__)


async def delete_namespace(connection: TemporalConnection, settings: Settings, project: str) -> None:
    """Delete `project`'s namespace (its project is gone, no run of it open), best effort; a missing one is fine."""
    if is_factory(project):
        return
    namespace = project_namespace(settings.temporal, project)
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
