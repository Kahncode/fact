"""
A project's Temporal namespace: registered with the project and before its runner connects, and removed with it.
"""

from datetime import timedelta
from http import HTTPStatus

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.api.auth import pool_tokens
from fact.api.temporal_jwt import TemporalJwtSigner
from fact.api.temporal_namespaces import register_active, register_namespace
from fact.core.enums import ProjectStatus
from fact.core.github import app as github_app
from fact.core.models import Project
from fact.core.runner_auth import POOL_TOKENS_HEADER
from fastapi import FastAPI
from httpx import AsyncClient
from onboarding_env import HOME, NAME, FakeHome, FakeTemporal
from run_start_env import Connection
from temporalio.api.operatorservice.v1 import DeleteNamespaceRequest
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, RegisterNamespaceRequest
from temporalio.service import RPCError, RPCStatusCode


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
async def test_registering_a_project_registers_its_namespace_once(
    app: FastAPI, client: AsyncClient, temporal: NamespacedTemporal
) -> None:
    created = await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})

    assert created.status_code == HTTPStatus.CREATED, created.text
    assert temporal.registered == [f"fact-{NAME}"]
    assert not await register_namespace(app.state.temporal, app.state.settings, NAME)  # it exists: nothing more
    assert temporal.registered == [f"fact-{NAME}"]


@pytest.mark.usefixtures("github")
async def test_abandoning_a_project_removes_its_namespace(client: AsyncClient, temporal: NamespacedTemporal) -> None:
    assert (await client.post("/api/v1/projects", json={"name": NAME, "home": HOME})).status_code == HTTPStatus.CREATED

    abandoned = await client.request("DELETE", f"/api/v1/projects/{NAME}", json={"name": NAME})

    assert abandoned.status_code == HTTPStatus.NO_CONTENT, abandoned.text
    assert temporal.deleted == [f"fact-{NAME}"]


async def test_the_apis_start_registers_every_active_projects_namespace_an_emptied_temporal_lost(
    app: FastAPI, temporal: NamespacedTemporal
) -> None:
    async with app.state.sessions() as session:
        session.add(Project(name="onboarding", home_repo="o/onboarding", status=ProjectStatus.ONBOARDING))
        await session.commit()
    temporal.registered.append("fact-remote")  # still there
    app.state.temporal = Connection(None)  # Temporal does not answer yet

    async def answers_after(_seconds: float) -> None:
        app.state.temporal = Connection(temporal)  # type: ignore[arg-type]

    await register_active(app.state, retries=(1.0,), sleep=answers_after)

    assert temporal.registered == ["fact-remote", "fact-fact"]


async def test_a_runners_jwt_registers_the_missing_namespaces_of_its_projects_but_never_a_deleted_ones(
    app: FastAPI, client: AsyncClient, temporal: NamespacedTemporal
) -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    app.state.temporal_jwt = TemporalJwtSigner(key.decode(), timedelta(minutes=10))
    async with app.state.sessions() as session:
        session.add(Project(name="older", home_repo="o/older", status=ProjectStatus.ACTIVE))  # than its namespace
        await session.commit()
        tokens = [(await pool_tokens.create(session, f"{name}/docker", "pc")).token for name in ("older", "deleted")]
    runner = {"Authorization": f"Bearer {tokens[0]}", POOL_TOKENS_HEADER: tokens[1], "X-Fact-Machine-Id": "machine-1"}

    for _ in range(2):  # its start, then a refresh
        issued = await client.post("/api/v1/runner/temporal-token", headers=runner)
        assert issued.status_code == HTTPStatus.OK, issued.text

    assert temporal.registered == ["fact-older"]
