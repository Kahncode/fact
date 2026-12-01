"""
Worker Deployment Versioning for project workflow workers: one deployment per project, pinned runs.

Each project's workflow worker polls `wf-<project>` as version `<factory SHA>+<home SHA>` of deployment
`wf-<project>`, with `PINNED` as the default behaviour, so a run finishes on the version it started on. On start the
worker makes its version the deployment's current one, so new runs go to it. A version replaced as current is
`DRAINING` while runs are pinned to it, then `DRAINED` (`version_drained`): its worker may stop then. A project the
registry no longer lists has its whole deployment deleted (`delete_deployment`).
"""

import asyncio
from collections.abc import Awaitable

from fact.core.logging import get_logger
from fact.worker.loader import ProjectWorkflows
from temporalio.api.deployment.v1 import WorkerDeploymentVersion as VersionMessage
from temporalio.api.enums.v1 import VersionDrainageStatus, WorkerDeploymentVersionStatus
from temporalio.api.workflowservice.v1 import (
    DeleteWorkerDeploymentRequest,
    DeleteWorkerDeploymentVersionRequest,
    DescribeWorkerDeploymentRequest,
    DescribeWorkerDeploymentVersionRequest,
    SetWorkerDeploymentCurrentVersionRequest,
)
from temporalio.client import Client
from temporalio.common import VersioningBehavior, WorkerDeploymentVersion
from temporalio.service import RPCError, RPCStatusCode
from temporalio.worker import WorkerDeploymentConfig

log = get_logger(__name__)

SET_CURRENT_ATTEMPTS = 10
SET_CURRENT_DELAY_S = 0.5
IDENTITY = "fact-worker"


def deployment_config(loaded: ProjectWorkflows) -> WorkerDeploymentConfig:
    version = WorkerDeploymentVersion(deployment_name=loaded.deployment_name, build_id=loaded.version)
    return WorkerDeploymentConfig(
        version=version, use_worker_versioning=True, default_versioning_behavior=VersioningBehavior.PINNED
    )


async def set_current_version(client: Client, loaded: ProjectWorkflows, delay_s: float = SET_CURRENT_DELAY_S) -> None:
    """
    Make the worker's version current for its deployment; retried while the server registers the new version.

    Runs pinned to an older version keep waiting for a worker of that version (stop and restart them to move on).
    Task queues the previous current version polls and this one does not yet (its runner's) are no refusal.
    """
    request = SetWorkerDeploymentCurrentVersionRequest(
        namespace=client.namespace,
        deployment_name=loaded.deployment_name,
        build_id=loaded.version,
        identity=IDENTITY,
        allow_no_pollers=True,
        # the version's runner polls its `runner-*` queues only once this control worker is through its start, which
        # needs the version current first: Temporal would refuse while the previous version's runner polls them
        ignore_missing_task_queues=True,
    )
    for attempt in range(1, SET_CURRENT_ATTEMPTS + 1):
        try:
            await client.workflow_service.set_worker_deployment_current_version(request)
        except RPCError as exc:
            if attempt == SET_CURRENT_ATTEMPTS:
                raise
            log.debug("set_current_version_retry", deployment=loaded.deployment_name, error=str(exc))
            await asyncio.sleep(delay_s * attempt)
        else:
            log.info("current_version_set", deployment=loaded.deployment_name, version=loaded.version)
            return


async def version_drained(client: Client, loaded: ProjectWorkflows) -> bool:
    """
    Return whether no run is pinned to the version any more: Temporal reports it `DRAINED`, or does not know it.

    A current, ramping or `DRAINING` version, or one whose drainage Temporal has not checked yet, is not drained.
    Temporal checks the drainage of a version every few minutes, so this turns true a few minutes after its last run.
    """
    request = DescribeWorkerDeploymentVersionRequest(
        namespace=client.namespace,
        deployment_version=VersionMessage(deployment_name=loaded.deployment_name, build_id=loaded.version),
    )
    try:
        response = await client.workflow_service.describe_worker_deployment_version(request)
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:  # never polled: nothing is pinned to it
            return True
        raise
    info = response.worker_deployment_version_info
    if info.status == WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_DRAINED:
        return True
    serving = info.status in (
        WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_CURRENT,
        WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_RAMPING,
    )
    return not serving and info.drainage_info.status == VersionDrainageStatus.VERSION_DRAINAGE_STATUS_DRAINED


async def delete_deployment(client: Client, deployment_name: str) -> None:
    """
    Delete a deleted project's deployment: unset its current version, delete every version, then the deployment.

    Nothing drains: the API refuses to delete a project while one of its runs is open. Temporal refuses to delete a
    version that still has pollers (for a few minutes after its workers stopped): the `RPCError` is raised and the
    caller tries again later. A deployment already gone is done.
    """
    namespace = client.namespace
    try:
        described = await client.workflow_service.describe_worker_deployment(
            DescribeWorkerDeploymentRequest(namespace=namespace, deployment_name=deployment_name)
        )
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:
            return
        raise
    info = described.worker_deployment_info
    if info.routing_config.current_deployment_version.build_id:  # to unversioned: a current version is not deleted
        await client.workflow_service.set_worker_deployment_current_version(
            SetWorkerDeploymentCurrentVersionRequest(
                namespace=namespace, deployment_name=deployment_name, build_id="", identity=IDENTITY
            )
        )
    for summary in info.version_summaries:
        await _ignore_not_found(
            client.workflow_service.delete_worker_deployment_version(
                DeleteWorkerDeploymentVersionRequest(
                    namespace=namespace,
                    deployment_version=summary.deployment_version,
                    skip_drainage=True,
                    identity=IDENTITY,
                )
            )
        )
    await _ignore_not_found(
        client.workflow_service.delete_worker_deployment(
            DeleteWorkerDeploymentRequest(namespace=namespace, deployment_name=deployment_name, identity=IDENTITY)
        )
    )
    log.info("deployment_deleted", deployment=deployment_name)


async def _ignore_not_found(call: Awaitable[object]) -> None:
    try:
        await call
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
