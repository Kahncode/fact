"""
What the CLI changes in Temporal itself: deleting drained worker deployment versions, and the namespace retention.

`fact reset` deletes the scheduled tasks' Schedules (`fact-schedule-*`, `fact_schedules`, `delete_schedule`), each in its
project's namespace.

`fact dev` sets the `default` namespace's retention (`temporal.retention_days`) once Temporal accepts connections, so
Temporal deletes closed workflow histories itself; each project's namespace is registered with the same retention by
the API (`fact.core.temporal_namespaces`). `fact cleanup` deletes the versions
of the generations it removes, each in its project's namespace.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta

from fact.cli.drainage import in_namespace
from fact.cli.supervisor import Changes, port_open
from fact.core.schedule_config import TEMPORAL_SCHEDULE_PREFIX
from fact.core.settings import Settings
from fact.core.temporal_namespaces import PROJECT_PREFIX
from fact.core.version_drainage import TIMEOUT_S, Version, asked
from google.protobuf.duration_pb2 import Duration
from temporalio.api.deployment.v1 import WorkerDeploymentVersion
from temporalio.api.namespace.v1 import NamespaceConfig
from temporalio.api.workflowservice.v1 import (
    DeleteWorkerDeploymentVersionRequest,
    DescribeNamespaceRequest,
    ListNamespacesRequest,
    UpdateNamespaceRequest,
)
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode

IDENTITY = "fact-cli"
RETRY_S = 5.0  # between two tries at setting the retention
DELETE_TRY_S = 5.0  # one try at deleting a version: a server that just started may never answer it


async def _connect(settings: Settings, namespace: str | None = None) -> Client:
    return await Client.connect(settings.temporal.address, namespace=namespace or settings.temporal.namespace)


async def _delete(client: Client, version: Version) -> str | None:
    """Delete one version, asked again while Temporal does not answer; return why it refused, None once it is gone."""
    deployment, build_id = version
    request = DeleteWorkerDeploymentVersionRequest(
        namespace=client.namespace,
        deployment_version=WorkerDeploymentVersion(deployment_name=deployment, build_id=build_id),
        identity=IDENTITY,
    )
    try:
        await asked(
            lambda: asyncio.wait_for(client.workflow_service.delete_worker_deployment_version(request), DELETE_TRY_S)
        )
    except RPCError as exc:
        return None if exc.status == RPCStatusCode.NOT_FOUND else exc.message or str(exc)
    return None


def delete_versions(settings: Settings, versions: Sequence[Version]) -> dict[Version, str]:
    """Delete each version from Temporal; return why for each one it refused (or every one, when it is down)."""
    if not versions:
        return {}

    async def run() -> dict[Version, str]:
        async with asyncio.timeout(TIMEOUT_S * 3):
            base = await _connect(settings)
            return {v: e for v in versions if (e := await _delete(in_namespace(base, v), v)) is not None}

    try:
        return asyncio.run(run())
    except (RPCError, RuntimeError, OSError, TimeoutError) as exc:
        return dict.fromkeys(versions, f"Temporal cannot be reached ({str(exc) or type(exc).__name__})")


class TemporalUnreachableError(RuntimeError):
    """Temporal did not answer: its address is down or refused the call."""


def _run[T](call: Callable[[Client], Awaitable[T]], settings: Settings) -> T:
    async def run() -> T:
        async with asyncio.timeout(TIMEOUT_S):
            return await call(await _connect(settings))

    try:
        return asyncio.run(run())
    except (RPCError, RuntimeError, OSError, TimeoutError) as exc:
        raise TemporalUnreachableError(str(exc) or type(exc).__name__) from exc


def answers(settings: Settings) -> bool:
    """Return whether Temporal serves requests: a just started one accepts connections before it knows its namespaces."""

    async def count(client: Client) -> None:
        await client.count_workflows()

    try:
        _run(count, settings)
    except TemporalUnreachableError:
        return False
    return True


async def _project_namespaces(client: Client) -> list[str]:
    """Return every project's namespace on the server (`fact-<project>`), a page at a time."""
    found: list[str] = []
    request = ListNamespacesRequest()
    while True:
        page = await client.workflow_service.list_namespaces(request)
        found += [n.namespace_info.name for n in page.namespaces if n.namespace_info.name.startswith(PROJECT_PREFIX)]
        if not page.next_page_token:
            return sorted(found)
        request = ListNamespacesRequest(next_page_token=page.next_page_token)


def fact_schedules(settings: Settings) -> list[tuple[str, str]]:
    """Return each scheduled task's Schedule, (its project's namespace, its id); raise `TemporalUnreachableError`."""

    async def ids(client: Client) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        for namespace in await _project_namespaces(client):
            schedules = await (await _connect(settings, namespace)).list_schedules()
            found += [(namespace, s.id) async for s in schedules if s.id.startswith(TEMPORAL_SCHEDULE_PREFIX)]
        return sorted(found)

    return _run(ids, settings)


def delete_schedule(settings: Settings, namespace: str, schedule_id: str) -> str | None:
    """Delete one Schedule of a project's namespace; return why it could not be, or None once it is gone."""

    async def delete(_base: Client) -> None:
        client = await _connect(settings, namespace)
        try:
            await client.get_schedule_handle(schedule_id).delete()
        except RPCError as exc:
            if exc.status != RPCStatusCode.NOT_FOUND:
                raise

    try:
        _run(delete, settings)
    except TemporalUnreachableError as exc:
        return str(exc)
    return None


async def set_retention(settings: Settings) -> None:
    """Make the namespace keep closed workflow histories `temporal.retention_days`."""
    client = await _connect(settings)
    ttl = Duration()
    ttl.FromTimedelta(timedelta(days=settings.temporal.retention_days))
    request = UpdateNamespaceRequest(
        namespace=client.namespace, config=NamespaceConfig(workflow_execution_retention_ttl=ttl)
    )
    await client.workflow_service.update_namespace(request)


async def retention(settings: Settings) -> timedelta:
    """Return the namespace's retention, as Temporal reports it."""
    client = await _connect(settings)
    response = await client.workflow_service.describe_namespace(DescribeNamespaceRequest(namespace=client.namespace))
    return response.config.workflow_execution_retention_ttl.ToTimedelta()


class NamespaceRetention:
    """A `fact dev` restarter that sets the namespace retention once Temporal is up, then does nothing."""

    def __init__(
        self,
        settings: Settings,
        endpoint: tuple[str, int],
        log: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings, self._endpoint, self._log, self._clock = settings, endpoint, log, clock
        self.done = False
        self._next = 0.0

    def __call__(self) -> Changes | None:
        if self.done or self._clock() < self._next:
            return None
        self._next = self._clock() + RETRY_S
        if not port_open(*self._endpoint):
            return None
        try:
            asyncio.run(asyncio.wait_for(set_retention(self._settings), TIMEOUT_S))
        except (RPCError, RuntimeError, OSError, TimeoutError) as exc:
            self._log(f"cannot set the Temporal namespace retention yet: {exc}")
            return None
        self.done = True
        days = self._settings.temporal.retention_days
        self._log(
            f"Temporal keeps closed workflow histories {days} days (namespace {self._settings.temporal.namespace})"
        )
        return None
