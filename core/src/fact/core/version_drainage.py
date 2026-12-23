"""
Which worker deployment versions still need a worker: the rules Temporal is asked by.

A version needs one while it is current or ramping (new runs go to it), while its drainage status is `DRAINING`
(runs are still pinned to it), or while a workflow pinned to it is open, of any sort (a run, a chat, a hook): the
status is refreshed every few minutes, and a server that just started may not know the version yet. Any other has
nothing left to serve. A server that just started, or one under load, answers some calls with a passing error
(`TRANSIENT`) while its system workflows catch up: the call is tried again until the version's time is up, so such an
error never stands for "Temporal cannot tell".

Each version is asked in its own project's namespace (`fact.core.temporal_namespaces`), its deployment named
`wf-<project>` (`builtin-<project>` for fact's built-in workflows), within its own `TIMEOUT_S`, `CONCURRENCY` at once: many versions make the answer longer
(`answer_time_s`), never "cannot tell". The CLI's supervisors ask Temporal by these rules (`fact.cli.drainage`), and
the API answers a runner, whose Temporal JWT may not ask, by them too (`fact.api.routers.runner_versions`).

Needs `temporalio`, which `fact-api` and `fact-cli` depend on; the harness, which imports `fact.core` in the sandbox,
never imports this module.
"""

import asyncio
import math
from collections.abc import Awaitable, Callable, Iterable

from temporalio.api.deployment.v1 import WorkerDeploymentVersion
from temporalio.api.enums.v1 import VersionDrainageStatus, WorkerDeploymentVersionStatus
from temporalio.api.workflowservice.v1 import (
    DescribeNamespaceRequest,
    DescribeWorkerDeploymentVersionRequest,
    DescribeWorkerDeploymentVersionResponse,
)
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode

TIMEOUT_S = 10.0  # each version's check
CONCURRENCY = 8  # versions asked at once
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
# what makes the answer "Temporal cannot tell": down, refusing, or a version past its time
CANNOT_TELL = (RPCError, RuntimeError, OSError, TimeoutError)
Version = tuple[str, str]  # (deployment name, build id)
ClientOf = Callable[[Version], Awaitable[Client]]  # the client of a version's namespace
SERVING = (
    WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_CURRENT,
    WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_RAMPING,
)


def answer_time_s(count: int) -> float:
    """Return the longest `versions_needing_worker` takes over `count` versions: each its own time, `CONCURRENCY` at once."""
    return TIMEOUT_S * max(1, math.ceil(count / CONCURRENCY))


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


async def version_needs_worker(client: Client, version: Version) -> bool:
    """Return whether `version` needs a worker, `client` being of its namespace; raises while Temporal cannot tell."""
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


async def versions_needing_worker(client_of: ClientOf, versions: Iterable[Version]) -> set[Version]:
    """
    Return those of `versions` that need a worker, each asked within its own `TIMEOUT_S`, `CONCURRENCY` at once.

    Raises one of `CANNOT_TELL` when any of them cannot be told (the others' calls are cancelled): a version that
    cannot be told might need a worker.
    """
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(version: Version) -> bool:
        async with gate, asyncio.timeout(TIMEOUT_S):
            return await version_needs_worker(await client_of(version), version)

    wanted = list(dict.fromkeys(versions))
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(one(version)) for version in wanted]
    except ExceptionGroup as failed:
        raise _first(failed) from None
    return {version for version, task in zip(wanted, tasks, strict=True) if task.result()}


def _first(failed: BaseExceptionGroup) -> BaseException:
    error = failed.exceptions[0]
    return _first(error) if isinstance(error, BaseExceptionGroup) else error
