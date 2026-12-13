"""
A worker's Temporal clients: one per namespace on one connection; the factory's own work stays in its namespace.

`_factory`'s runs and `fire_schedule` (`clients.factory`) use the factory's namespace, each project its own. The control
worker registers a project's namespace once, before serving it.
"""

from unittest.mock import MagicMock

import pytest
from fact.core.factory_project import FACTORY_PROJECT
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
    return TemporalClients(Client(connection, namespace="default"), TEMPORAL)


def test_the_factorys_work_stays_in_its_namespace_and_each_project_has_its_own_on_one_connection() -> None:
    clients = _clients()

    assert clients.factory.namespace == "default"  # `fire_schedule` and the leftover Schedule
    assert clients.of(FACTORY_PROJECT) is clients.factory  # onboarding, AI edit
    assert clients.of("acme").namespace == "fact-acme"
    assert clients.of("acme") is clients.of("acme")
    assert clients.of("acme").service_client is clients.factory.service_client  # one connection, one JWT


async def test_the_control_worker_registers_a_projects_namespace_once_and_never_the_factorys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = FakeService("default")
    clients = _clients(service)
    monkeypatch.setattr(namespaces, "_usable", _usable_at_once)

    assert await register_namespace(clients, TEMPORAL, "acme")
    assert not await register_namespace(clients, TEMPORAL, "acme")
    assert not await register_namespace(clients, TEMPORAL, FACTORY_PROJECT)

    assert service.registered == [("fact-acme", 14)]  # the factory namespace's retention


async def _usable_at_once(_client: Client) -> None:
    """Return at once: the fake server serves a namespace as soon as it is registered."""
