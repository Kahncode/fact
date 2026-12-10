"""
A project's Temporal namespace: registered with the project, idempotently, and removed with it.

The project's onboarding run is the factory project's, so it starts in the factory's own namespace.
"""

from datetime import timedelta
from http import HTTPStatus

import pytest
from fact.api.temporal_namespaces import register_namespace
from fact.core.github import app as github_app
from fastapi import FastAPI
from httpx import AsyncClient
from run_start_env import Connection
from temporalio.api.operatorservice.v1 import DeleteNamespaceRequest
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, RegisterNamespaceRequest
from temporalio.service import RPCError, RPCStatusCode
from test_project_onboarding import HOME, NAME, FakeHome, FakeTemporal


class NamespacedTemporal(FakeTemporal):
    """Also registers, describes and deletes namespaces, recording each registered and deleted one."""

    def __init__(self) -> None:
        super().__init__()
        self.registered: list[str] = []
        self.deleted: list[str] = []
        self.workflow_service = self.operator_service = self

    async def describe_namespace(self, request: DescribeNamespaceRequest) -> None:
        if request.namespace not in self.registered:
            msg = f"namespace {request.namespace} not found"
            raise RPCError(msg, RPCStatusCode.NOT_FOUND, b"")

    async def register_namespace(self, request: RegisterNamespaceRequest) -> None:
        assert request.workflow_execution_retention_period.ToTimedelta() == timedelta(days=30)  # the factory's
        self.registered.append(request.namespace)

    async def delete_namespace(self, request: DeleteNamespaceRequest) -> None:
        self.deleted.append(request.namespace)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeHome:
    fake = FakeHome()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: fake)
    return fake


@pytest.fixture
def temporal(app: FastAPI) -> NamespacedTemporal:
    fake = NamespacedTemporal()
    app.state.temporal = Connection(fake)  # type: ignore[arg-type]
    return fake


@pytest.mark.usefixtures("github")
async def test_registering_a_project_registers_its_namespace_once_and_its_onboarding_stays_the_factorys(
    app: FastAPI, client: AsyncClient, temporal: NamespacedTemporal
) -> None:
    created = await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})

    assert created.status_code == HTTPStatus.CREATED, created.text
    assert temporal.registered == [f"fact-{NAME}"]
    assert app.state.temporal.namespaces[-1] == "default"  # onboarding is a `_factory` run: the factory's namespace
    assert not await register_namespace(app.state.temporal, app.state.settings, NAME)  # it exists: nothing more
    assert temporal.registered == [f"fact-{NAME}"]


@pytest.mark.usefixtures("github")
async def test_abandoning_a_project_removes_its_namespace(client: AsyncClient, temporal: NamespacedTemporal) -> None:
    assert (await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})).status_code == HTTPStatus.CREATED

    abandoned = await client.post(f"/api/v1/projects/{NAME}/abandon", json={"close_pr": False})

    assert abandoned.status_code == HTTPStatus.OK, abandoned.text
    assert temporal.deleted == [f"fact-{NAME}"]
