"""
`POST /api/v1/runner/versions-in-use`: a runner learns which versions of its projects still need a worker.

Project `fact` of the test settings runs on its pool `fact/docker`; the factory project's versions are every runner's.
Temporal is a fake holding each version's status and the workflows open on it, per namespace.
"""

from http import HTTPStatus

from fact.api.auth import pool_tokens
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from fastapi import FastAPI
from httpx import AsyncClient
from temporalio.api.deployment.v1 import VersionDrainageInfo, WorkerDeploymentVersionInfo
from temporalio.api.enums.v1 import VersionDrainageStatus, WorkerDeploymentVersionStatus
from temporalio.api.workflowservice.v1 import (
    DescribeNamespaceRequest,
    DescribeWorkerDeploymentVersionRequest,
    DescribeWorkerDeploymentVersionResponse,
)
from temporalio.client import WorkflowExecutionCount
from temporalio.service import RPCError, RPCStatusCode

URL = "/api/v1/runner/versions-in-use"
Status = WorkerDeploymentVersionStatus
Drainage = VersionDrainageStatus


class FakeTemporal:
    """`app.state.temporal`: versions by (namespace, deployment, build id), with the workflows open on each."""

    address = "fake"

    def __init__(self) -> None:
        self.versions: dict[tuple[str, str, str], tuple[int, int]] = {}  # its status and drainage status
        self.open: dict[tuple[str, str], int] = {}  # (namespace, `deployment:build`) to its open workflows
        self.asked: set[str] = set()  # the namespaces asked about

    async def client(self, namespace: str | None = None) -> _Client:
        assert namespace is not None
        self.asked.add(namespace)
        return _Client(self, namespace)


class _Client:
    def __init__(self, temporal: FakeTemporal, namespace: str) -> None:
        self.temporal, self.namespace, self.workflow_service = temporal, namespace, self

    async def describe_worker_deployment_version(
        self, request: DescribeWorkerDeploymentVersionRequest
    ) -> DescribeWorkerDeploymentVersionResponse:
        version = request.deployment_version
        found = self.temporal.versions.get((self.namespace, version.deployment_name, version.build_id))
        if found is None:
            msg = "no such version"
            raise RPCError(msg, RPCStatusCode.NOT_FOUND, b"")
        status, drainage = found
        info = WorkerDeploymentVersionInfo(status=status, drainage_info=VersionDrainageInfo(status=drainage))  # type: ignore[arg-type]
        return DescribeWorkerDeploymentVersionResponse(worker_deployment_version_info=info)

    async def describe_namespace(self, request: DescribeNamespaceRequest) -> object:
        return request

    async def count_workflows(self, query: str) -> WorkflowExecutionCount:
        version = query.split('TemporalWorkerDeploymentVersion="')[1].rstrip('"')
        return WorkflowExecutionCount(count=self.temporal.open.get((self.namespace, version), 0), groups=[])


async def _runner(app: FastAPI, pool: str) -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "pc")).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "pc"}


def _asked(*versions: tuple[str, str]) -> dict[str, list[dict[str, str]]]:
    return {"versions": [{"deployment": d, "build_id": b} for d, b in versions]}


async def test_a_runner_learns_which_of_its_projects_versions_need_a_worker(
    app: FastAPI, client: AsyncClient, settings: Settings
) -> None:
    temporal = app.state.temporal = FakeTemporal()
    own, factory = project_namespace(settings.temporal, "fact"), settings.temporal.namespace
    temporal.versions = {
        (own, "wf-fact", "current"): (Status.WORKER_DEPLOYMENT_VERSION_STATUS_CURRENT, 0),
        (own, "wf-fact", "draining"): (
            Status.WORKER_DEPLOYMENT_VERSION_STATUS_DRAINING,
            Drainage.VERSION_DRAINAGE_STATUS_DRAINING,
        ),
        (own, "wf-fact", "drained"): (
            Status.WORKER_DEPLOYMENT_VERSION_STATUS_DRAINED,
            Drainage.VERSION_DRAINAGE_STATUS_DRAINED,
        ),
        (own, "wf-fact", "chat"): (
            Status.WORKER_DEPLOYMENT_VERSION_STATUS_DRAINED,
            Drainage.VERSION_DRAINAGE_STATUS_DRAINED,
        ),
        (own, "builtin-fact", "draining"): (  # fact's built-in workflows, a chat pinned to them
            Status.WORKER_DEPLOYMENT_VERSION_STATUS_DRAINING,
            Drainage.VERSION_DRAINAGE_STATUS_DRAINING,
        ),
        (factory, "wf-_factory", "ramping"): (Status.WORKER_DEPLOYMENT_VERSION_STATUS_RAMPING, 0),
        ("fact-other", "wf-other", "current"): (Status.WORKER_DEPLOYMENT_VERSION_STATUS_CURRENT, 0),
    }
    temporal.open = {(own, "wf-fact:chat"): 1}  # a chat still open on a drained version
    needed = [
        ("wf-fact", "current"),
        ("wf-fact", "draining"),
        ("wf-fact", "chat"),
        ("builtin-fact", "draining"),
        ("wf-_factory", "ramping"),
    ]
    # another project's version, one that never existed, and one of no project: never named, never asked about
    unanswered = [
        ("wf-fact", "drained"),
        ("wf-other", "current"),
        ("builtin-other", "current"),
        ("wf-ghost", "current"),
        ("no-project", "x"),
    ]

    answer = await client.post(URL, json=_asked(*needed, *unanswered), headers=await _runner(app, "fact/docker"))

    assert answer.status_code == HTTPStatus.OK, answer.text
    assert [(v["deployment"], v["build_id"]) for v in answer.json()["in_use"]] == needed
    assert temporal.asked == {own, factory}
    refused = await client.post(URL, json=_asked(*needed))  # the factory's own credential serves no pool
    assert refused.status_code == HTTPStatus.FORBIDDEN


async def test_while_temporal_cannot_tell_the_runner_is_told_so(app: FastAPI, client: AsyncClient) -> None:
    answer = await client.post(URL, json=_asked(("wf-fact", "b")), headers=await _runner(app, "fact/docker"))

    assert answer.status_code == HTTPStatus.SERVICE_UNAVAILABLE
