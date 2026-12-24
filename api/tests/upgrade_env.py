"""
Shared by the upgrade tests: a Temporal fake recording each cancel and termination, and a runner saying it serves.

The fake's `deployments` say which version is current, as Temporal does once a runner made its own so.
"""

from datetime import UTC, datetime
from http import HTTPStatus

from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import FakeHandle, FakeTemporal
from temporalio.api.deployment.v1 import RoutingConfig, WorkerDeploymentInfo, WorkerDeploymentVersion
from temporalio.api.workflowservice.v1 import DescribeWorkerDeploymentRequest, DescribeWorkerDeploymentResponse

OLD, NEW = "a" * 40, "b" * 40


class Deployments:
    """Temporal's workflow service: every deployment has `sha`'s version current, but those `refused` keep theirs."""

    def __init__(self, sha: str) -> None:
        self.sha = sha
        self.refused: dict[str, str] = {}  # deployment -> the factory SHA of the version still current

    async def describe_worker_deployment(
        self, request: DescribeWorkerDeploymentRequest
    ) -> DescribeWorkerDeploymentResponse:
        name = request.deployment_name
        assert request.namespace == f"fact-{name.partition('-')[2]}"  # a deployment lives in its project's namespace
        version = WorkerDeploymentVersion(
            deployment_name=name, build_id=f"{self.refused.get(name, self.sha)[:12]}+config"
        )
        routing = RoutingConfig(current_deployment_version=version)
        return DescribeWorkerDeploymentResponse(worker_deployment_info=WorkerDeploymentInfo(routing_config=routing))


class Handle(FakeHandle):
    async def cancel(self, *, reason: str) -> None:
        self.temporal.cancelled.append((self.workflow_id, reason))  # type: ignore[attr-defined]

    async def terminate(self, *, reason: str) -> None:
        self.temporal.terminated.append((self.workflow_id, reason))  # type: ignore[attr-defined]


class Temporal(FakeTemporal):
    def __init__(self, sha: str = OLD) -> None:
        super().__init__()
        self.workflow_service = Deployments(sha)
        self.cancelled: list[tuple[str, str]] = []
        self.terminated: list[tuple[str, str]] = []

    def get_workflow_handle(self, workflow_id: str) -> Handle:
        return Handle(self, workflow_id)


async def served(client: AsyncClient, sha: str, headers: dict[str, str]) -> None:
    """Say a runner serves `sha`, as it does every minute; what that moves on is done once this returns."""
    response = await client.post("/api/v1/runner/upgrade/served", json={"factory_sha": sha}, headers=headers)
    assert response.status_code == HTTPStatus.NO_CONTENT, response.text


async def end(client: AsyncClient, run_id: str, outcome: str) -> None:
    ended = {"status": "finished", "outcome": outcome, "ended_at": datetime.now(UTC).isoformat()}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended)).status_code == HTTPStatus.OK


async def run_of(app: FastAPI, run_id: str) -> Run:
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return run
