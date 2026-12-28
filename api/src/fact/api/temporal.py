"""
The API's Temporal client: connected on first use, so the API starts even while Temporal is down.

One connection serves every namespace (`fact.core.temporal_namespaces`): `client(namespace)` returns a client of that
namespace on it, one of the namespace it connects with (`temporal.namespace`) without one. A run's calls go to its project's
namespace (`run_client`).
"""

import asyncio
from collections.abc import Iterable

from fact.core.models import Project, Run
from fact.core.settings import Settings
from fact.core.temporal_namespaces import project_namespace
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import RPCError, RPCStatusCode


class TemporalConnection:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._clients: dict[str, Client] = {}  # namespace -> its client on the one connection (speed only)
        self._lock = asyncio.Lock()

    @property
    def address(self) -> str:
        return self._settings.temporal.address

    async def client(self, namespace: str | None = None) -> Client:
        """Return the client of `namespace` (None: the one it connects with), connecting on first use."""
        first = self._settings.temporal.namespace
        async with self._lock:
            if first not in self._clients:
                self._clients[first] = await Client.connect(
                    self._settings.temporal.address, namespace=first, data_converter=pydantic_data_converter
                )
            wanted = namespace or first
            if wanted not in self._clients:
                config = self._clients[first].config()  # a copy
                config["namespace"] = wanted
                self._clients[wanted] = Client(**config)
            return self._clients[wanted]


async def connect_temporal(connection: TemporalConnection, namespace: str | None = None) -> Client:
    """Return the connection's client of `namespace` (None: the one it connects with); 503 while Temporal cannot be reached."""
    try:
        return await connection.client(namespace)
    except (RuntimeError, OSError) as exc:
        address = connection.address
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Cannot reach Temporal at {address}: {exc}") from exc


async def run_namespace(session: AsyncSession, run: Run) -> str:
    """Return the namespace `run`'s workflow lives in: its project's (`runs.project_id`)."""
    project = await session.get(Project, run.project_id)
    if project is None:  # a run's project is never deleted while it is referenced
        msg = f"run {run.id} names no project"
        raise LookupError(msg)
    return project_namespace(project.name)


async def run_client(connection: TemporalConnection, session: AsyncSession, run: Run) -> Client:
    """Return the client of `run`'s namespace; 503 while Temporal cannot be reached."""
    return await connect_temporal(connection, await run_namespace(session, run))


async def workflow_namespaces(session: AsyncSession, workflow_ids: Iterable[str]) -> dict[str, str]:
    """Return the namespace of each run's workflow among `workflow_ids` (its project's); one no run holds is left out."""
    wanted = list(workflow_ids)
    if not wanted:
        return {}
    query = select(Run.workflow_id, Project.name).join(Project, Project.id == Run.project_id)
    rows = await session.execute(query.where(Run.workflow_id.in_(wanted)))
    return {workflow_id: project_namespace(name) for workflow_id, name in rows}


def no_worker(run: Run) -> HTTPException:
    """Return the 503 of a call no worker answered in time: the workflow may still get it."""
    detail = f"No worker answered for {run.workflow_id}: is the project's worker running?"
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail)


def rpc_error(run: Run, exc: RPCError) -> HTTPException:
    """Map a Temporal refusal: a finished or unknown workflow is a conflict, anything else is Temporal failing."""
    if exc.status == RPCStatusCode.DEADLINE_EXCEEDED:
        return no_worker(run)
    if exc.status == RPCStatusCode.NOT_FOUND:
        return HTTPException(status.HTTP_409_CONFLICT, f"Run {run.workflow_id} is not running in Temporal: {exc}")
    return HTTPException(status.HTTP_502_BAD_GATEWAY, f"Temporal refused the call for {run.workflow_id}: {exc}")
