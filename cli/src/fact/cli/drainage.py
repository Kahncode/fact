"""
Ask Temporal which worker deployment versions still need a worker.

A version needs one while it is current or ramping (new runs go to it), while its drainage status is `DRAINING`
(runs are still pinned to it), or while a workflow pinned to it is open: the status is refreshed every few minutes, and
a server that just started may not know the version yet. Any other has nothing left to serve. A server that just
started, or one under load, answers some calls with a passing error (`TRANSIENT`) while its system workflows catch up:
the call is tried again until the check's time is up, so such an error never stands for "Temporal cannot tell". Each version
is asked in its project's namespace (`fact.core.temporal_namespaces`), its deployment named `wf-<project>`. Temporal is
reached as the workers reach it: over TLS and with a Temporal JWT when the settings say so (a runner outside the cloud),
the JWT asked of the API for each check.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path

import httpx
from fact.core.settings import Settings
from fact.core.settings_sections import TemporalSettings
from fact.core.temporal_namespaces import deployment_namespace
from temporalio.api.deployment.v1 import WorkerDeploymentVersion
from temporalio.api.enums.v1 import VersionDrainageStatus, WorkerDeploymentVersionStatus
from temporalio.api.workflowservice.v1 import (
    DescribeNamespaceRequest,
    DescribeWorkerDeploymentVersionRequest,
    DescribeWorkerDeploymentVersionResponse,
)
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode, TLSConfig

TIMEOUT_S = 10.0  # the whole check
RETRY_S = 0.5  # between two tries of a call Temporal answered with a passing error
# what a server that just started, or one under load, answers while its system workflows catch up: worth asking again
TRANSIENT = frozenset(
    {
        RPCStatusCode.UNAVAILABLE,
        RPCStatusCode.RESOURCE_EXHAUSTED,
        RPCStatusCode.DEADLINE_EXCEEDED,
        RPCStatusCode.ABORTED,
    }
)
JWT_PATH = "/api/v1/runner/temporal-token"
Version = tuple[str, str]  # (deployment name, build id)
SERVING = (
    WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_CURRENT,
    WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_RAMPING,
)


async def asked[T](call: Callable[[], Awaitable[T]]) -> T:
    """
    Make the call, again after `RETRY_S` while Temporal answers with a passing error or the call's own time is up.

    The caller's `asyncio.timeout` around it ends the tries.
    """
    while True:
        try:
            return await call()
        except RPCError as exc:
            if exc.status not in TRANSIENT:
                raise
        except TimeoutError:  # the call's own: the caller's arrives here as a cancellation
            pass
        await asyncio.sleep(RETRY_S)


def needs_worker(response: DescribeWorkerDeploymentVersionResponse) -> bool:
    info = response.worker_deployment_version_info
    if info.status in SERVING:
        return True
    return info.drainage_info.status == VersionDrainageStatus.VERSION_DRAINAGE_STATUS_DRAINING


async def _needs_worker(client: Client, version: Version) -> bool:
    deployment, build_id = version
    request = DescribeWorkerDeploymentVersionRequest(
        namespace=client.namespace,
        deployment_version=WorkerDeploymentVersion(deployment_name=deployment, build_id=build_id),
    )
    try:
        response = await asked(lambda: client.workflow_service.describe_worker_deployment_version(request))
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
    else:
        if needs_worker(response):
            return True
    return await _has_open_workflows(client, version)


async def _has_open_workflows(client: Client, version: Version) -> bool:
    try:
        await asked(
            lambda: client.workflow_service.describe_namespace(DescribeNamespaceRequest(namespace=client.namespace))
        )
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:  # its project was never served, or was deleted
            return False
        raise
    deployment, build_id = version
    query = f'ExecutionStatus="Running" AND TemporalWorkerDeploymentVersion="{deployment}:{build_id}"'
    return (await asked(lambda: client.count_workflows(query))).count > 0


def in_namespace(base: Client, settings: Settings, version: Version) -> Client:
    """Return a client of the namespace of `version`'s project, on `base`'s connection."""
    namespace = deployment_namespace(settings.temporal, version[0])
    return base if namespace == base.namespace else Client(**{**base.config(), "namespace": namespace})


def _tls(temporal: TemporalSettings) -> TLSConfig | bool:
    """Return the TLS the settings ask for, as the workers' (`fact.worker.client.tls_config`)."""
    if not temporal.tls:
        return False
    ca = None if temporal.ca_cert is None else Path(temporal.ca_cert).expanduser().read_bytes()
    return TLSConfig(server_root_ca_cert=ca, domain=temporal.server_name)


async def _jwt(settings: Settings, headers: Mapping[str, str]) -> str:
    async with httpx.AsyncClient(base_url=settings.api_url, headers=dict(headers), timeout=TIMEOUT_S) as http:
        response = await http.post(JWT_PATH)
        response.raise_for_status()
        return response.json()["token"]


async def _in_use(settings: Settings, versions: Sequence[Version], headers: Mapping[str, str]) -> set[Version]:
    temporal = settings.temporal
    jwt = await _jwt(settings, headers) if temporal.jwt else None
    base = await Client.connect(temporal.address, namespace=temporal.namespace, tls=_tls(temporal), api_key=jwt)
    return {v for v in versions if await _needs_worker(in_namespace(base, settings, v), v)}


def versions_in_use(
    settings: Settings, versions: Sequence[Version], *, headers: Mapping[str, str] | None = None
) -> set[Version] | None:
    """
    Return the versions that need a worker, or None when Temporal cannot tell (down, or an error).

    `headers`: the runner's credential (`fact.core.runner_auth.runner_headers`), which its Temporal JWT is asked with.
    """
    if not versions:
        return set()

    async def check() -> set[Version]:
        async with asyncio.timeout(TIMEOUT_S):
            return await _in_use(settings, versions, headers or {})

    try:
        return asyncio.run(check())
    except RPCError, RuntimeError, OSError, TimeoutError, httpx.HTTPError:
        return None
