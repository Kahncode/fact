"""
The worker's Temporal clients, one per namespace, on one connection (`fact.core.temporal_namespaces`).

Each project's workflows live in its own namespace (`fact-<project>`), `fire_schedule` included. A process connects once and takes a client of each namespace it serves from that
connection (`TemporalClients.of`). A runner's JWT is set on the connection, so its refresh reaches every namespace's client.

A process connected without a JWT registers a project's namespace before it serves the project (`register_namespace`, as
the API does, idempotently), so a dev server and an emptied Temporal get them back. A runner with a JWT cannot (it is a
`worker`'s): the API registers the namespaces that JWT names when it issues it (`fact.api.routers.temporal_tokens`), and
the runner refuses a project whose namespace is missing anyway (`in_namespaces`).
"""

import asyncio
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from fact.core.logging import get_logger
from fact.core.settings_sections import TemporalSettings
from fact.core.temporal_namespaces import project_namespace
from fact.worker.load_errors import LOAD, Refused
from google.protobuf.duration_pb2 import Duration
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, RegisterNamespaceRequest
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode

if TYPE_CHECKING:  # these two import this module
    from fact.worker.generation import Served
    from fact.worker.loader import ProjectWorkflows

log = get_logger(__name__)

USABLE_ATTEMPTS = 30  # a new namespace's first calls, a second apart, before its workers start anyway
USABLE_WAIT_S = 1.0


class TemporalClients:
    """A client per namespace on the connection of `base`, a client of any namespace."""

    def __init__(self, base: Client) -> None:
        self._clients: dict[str, Client] = {base.namespace: base}  # namespace -> its client (speed only)
        self._base = base

    def of(self, project: str) -> Client:
        """Return the client of `project`'s namespace."""
        return self.namespace(project_namespace(project))

    def namespace(self, namespace: str) -> Client:
        if namespace not in self._clients:
            config = self._base.config()  # a copy
            config["namespace"] = namespace
            self._clients[namespace] = Client(**config)
        return self._clients[namespace]


async def namespace_exists(client: Client) -> bool:
    """Return whether the client's namespace exists; raises what else Temporal answers."""
    try:
        await client.workflow_service.describe_namespace(DescribeNamespaceRequest(namespace=client.namespace))
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        return False
    return True


async def register_namespace(clients: TemporalClients, temporal: TemporalSettings, project: str) -> bool:
    """Register `project`'s namespace unless it exists, with `temporal.retention_days`; True when this call made it."""
    client = clients.of(project)
    namespace = client.namespace
    if await namespace_exists(client):
        return False
    retention = Duration()
    retention.FromTimedelta(timedelta(days=temporal.retention_days))
    request = RegisterNamespaceRequest(namespace=namespace, workflow_execution_retention_period=retention)
    try:
        await client.workflow_service.register_namespace(request)
    except RPCError as exc:
        if exc.status == RPCStatusCode.ALREADY_EXISTS:  # the API registered it meanwhile
            return False
        raise
    log.info("temporal_namespace_registered", project=project, namespace=namespace)
    await _usable(client)
    return True


async def _usable(client: Client) -> None:
    """Return once the frontend serves the new namespace: its cache learns of it within seconds, not at once."""
    for _ in range(USABLE_ATTEMPTS):
        try:
            await client.count_workflows()
        except RPCError as exc:
            if exc.status != RPCStatusCode.NOT_FOUND:
                raise
            await asyncio.sleep(USABLE_WAIT_S)
        else:
            return
    log.warning("temporal_namespace_not_usable_yet", namespace=client.namespace)


async def in_namespaces(clients: TemporalClients, served: Served) -> Served:
    """
    Refuse each project whose Temporal namespace does not exist, so the process serves the others.

    A runner's, which cannot register one (its JWT is a `worker`'s): the API does when it issues that JWT. The refusal
    is a `machine` one, so the config rounds load the project again until its namespace is there.
    """
    found: list[ProjectWorkflows] = []
    refused = list(served.refused)
    for project in served.projects:
        client = clients.of(project.project)
        if await namespace_exists(client):
            found.append(project)
            continue
        error = f"the project's Temporal namespace {client.namespace} does not exist"
        log.error("project_namespace_missing", project=project.project, namespace=client.namespace)
        refused.append(Refused(project.project, error, project.home_sha, cause=LOAD, pool=project.pool.name))
    return replace(served, projects=found, refused=refused)
