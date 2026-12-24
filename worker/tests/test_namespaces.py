"""
A worker's Temporal clients: one per namespace, each project its own, on one connection.

A worker connected without a JWT registers a project's namespace once, before serving it.
"""

from unittest.mock import MagicMock

import pytest
from fact.core.settings_sections import TemporalSettings
from fact.worker import namespaces
from fact.worker.namespaces import TemporalClients, register_namespace
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, RegisterNamespaceRequest
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode

TEMPORAL = TemporalSettings(namespace="default", retention_days=14)


class FakeService:
    """The workflow service of a server knowing `known` namespaces, registering others as asked."""

    def __init__(self, *known: str) -> None:
        self.known = list(known)
        self.registered: list[tuple[str, int]] = []  # (namespace, retention in days)

    async def describe_namespace(self, request: DescribeNamespaceRequest) -> None:
        if request.namespace not in self.known:
            msg = f"namespace {request.namespace} not found"
            raise RPCError(msg, RPCStatusCode.NOT_FOUND, b"")

    async def register_namespace(self, request: RegisterNamespaceRequest) -> None:
        self.known.append(request.namespace)
        self.registered.append((request.namespace, request.workflow_execution_retention_period.ToTimedelta().days))


def _clients(service: FakeService | None = None) -> TemporalClients:
    connection = MagicMock()
    connection.workflow_service = service or FakeService()
    return TemporalClients(Client(connection, namespace="default"))


def test_each_project_has_its_own_namespace_on_one_connection() -> None:
    clients = _clients()

    assert clients.of("acme").namespace == "fact-acme"
    assert clients.of("acme") is clients.of("acme")
    assert clients.of("acme").service_client is clients.of("beta").service_client  # one connection, one JWT


async def test_a_projects_missing_namespace_is_registered_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = FakeService("default")
    clients = _clients(service)
    monkeypatch.setattr(namespaces, "_usable", _usable_at_once)

    assert await register_namespace(clients, TEMPORAL, "acme")
    assert not await register_namespace(clients, TEMPORAL, "acme")

    assert service.registered == [("fact-acme", 14)]  # the factory namespace's retention


async def _usable_at_once(_client: Client) -> None:
    """Return at once: the fake server serves a namespace as soon as it is registered."""
