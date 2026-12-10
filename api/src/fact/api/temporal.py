"""
The API's Temporal client: connected on first use, so the API starts even while Temporal is down.

One connection serves every namespace (`fact.core.temporal_namespaces`): `client(namespace)` returns a client of that
namespace on it, the factory's own namespace (`temporal.namespace`) without one. A run's calls go to its project's
namespace (`run_client`).
"""

import asyncio
from collections.abc import Iterable

from fact.core.models import Project, Run
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter


class TemporalConnection:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._clients: dict[str, Client] = {}  # namespace -> its client on the one connection (speed only)
        self._lock = asyncio.Lock()

    @property
    def address(self) -> str:
        return self._settings.temporal.address

    async def client(self, namespace: str | None = None) -> Client:
        """Return the client of `namespace` (None: the factory's own), connecting on first use."""
        factory = self._settings.temporal.namespace
        async with self._lock:
            if factory not in self._clients:
                self._clients[factory] = await Client.connect(
                    self._settings.temporal.address, namespace=factory, data_converter=pydantic_data_converter
                )
            wanted = namespace or factory
            if wanted not in self._clients:
                self._clients[wanted] = Client(**{**self._clients[factory].config(), "namespace": wanted})
            return self._clients[wanted]


async def temporal_client(request: Request, namespace: str | None = None) -> Client:
    """Return the app's client of `namespace` (tests replace `app.state.temporal`); 503 while Temporal is unreachable."""
    return await connect_temporal(request.app.state.temporal, namespace)


async def connect_temporal(connection: TemporalConnection, namespace: str | None = None) -> Client:
    """Return the connection's client of `namespace` (None: the factory's); 503 while Temporal cannot be reached."""
    try:
        return await connection.client(namespace)
    except (RuntimeError, OSError) as exc:
        address = connection.address
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Cannot reach Temporal at {address}: {exc}") from exc


async def run_namespace(session: AsyncSession, settings: Settings, run: Run) -> str:
    """Return the namespace `run`'s workflow lives in: its project's (`runs.project_id`; `_factory`'s for its runs)."""
    project = await session.get(Project, run.project_id)
    if project is None:  # a run's project is never deleted while it is referenced
        msg = f"run {run.id} names no project"
        raise LookupError(msg)
    return project_namespace(settings.temporal, project.name)


async def run_client(connection: TemporalConnection, session: AsyncSession, settings: Settings, run: Run) -> Client:
    """Return the client of `run`'s namespace; 503 while Temporal cannot be reached."""
    return await connect_temporal(connection, await run_namespace(session, settings, run))


async def workflow_namespaces(session: AsyncSession, settings: Settings, workflow_ids: Iterable[str]) -> dict[str, str]:
    """Return the namespace of each run's workflow among `workflow_ids` (its project's); one no run holds is left out."""
    wanted = list(workflow_ids)
    if not wanted:
        return {}
    query = select(Run.workflow_id, Project.name).join(Project, Project.id == Run.project_id)
    rows = await session.execute(query.where(Run.workflow_id.in_(wanted)))
    return {workflow_id: project_namespace(settings.temporal, name) for workflow_id, name in rows}
