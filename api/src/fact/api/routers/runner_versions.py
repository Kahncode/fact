"""
Which of the worker deployment versions a runner asks about still need a worker, so it stops the others' workers.

`docs/as-built/upgrades.md`, When a generation stops. A runner's Temporal JWT may not ask Temporal this (it may not
describe the factory's versions nor count workflows, and reaches no namespace of a project it no longer serves), so
`POST /api/v1/runner/versions-in-use` (`runner`, pool tokens only: the factory's own credential serves no pool) asks
it for the runner, by the rules of `fact.core.version_drainage`: current, ramping, `DRAINING`, or an open workflow of
any sort pinned to it. It answers for the registered projects of the caller's pools and for the factory project, whose
versions every runner serves. A version of any other project, a deleted one included, is never asked about and never
named: the answer is the same whether it exists or not, and it keeps no generation, this runner no longer serving it.
While Temporal cannot tell, 503: the runner then stops nothing.
"""

from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import caller_pools
from fact.api.deps import get_session
from fact.api.temporal import TemporalConnection
from fact.core.activity_contract import WORKFLOW_QUEUE_PREFIX
from fact.core.factory_project import is_factory
from fact.core.models import Project
from fact.core.pools import pool_owner
from fact.core.temporal_namespaces import deployment_namespace
from fact.core.version_drainage import CANNOT_TELL, Version, versions_needing_worker
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(pool=True)])
Session = Annotated[AsyncSession, Depends(get_session)]
MAX_VERSIONS = 32  # versions in one call: a runner asks in batches (`fact.cli.drainage.BATCH`)
Name = Annotated[str, Field(min_length=1, max_length=300)]


class WorkerVersion(BaseModel):
    deployment: Name  # `wf-<project>`
    build_id: Name


class VersionsInUseIn(BaseModel):
    versions: list[WorkerVersion] = Field(max_length=MAX_VERSIONS)


class VersionsInUseOut(BaseModel):
    in_use: list[WorkerVersion]  # those of the versions asked about that need a worker


def _project(deployment: str) -> str | None:
    return deployment.removeprefix(WORKFLOW_QUEUE_PREFIX) if deployment.startswith(WORKFLOW_QUEUE_PREFIX) else None


async def _served(request: Request, session: AsyncSession, asked: list[Version]) -> list[Version]:
    """Return the versions of the projects the caller's pools serve that are registered, and the factory project's."""
    owners = {pool_owner(pool) for pool in caller_pools(request)}
    named = {p for d, _ in asked if (p := _project(d)) is not None and p in owners and not is_factory(p)}
    registered = (
        set((await session.scalars(select(Project.name).where(Project.name.in_(named)))).all()) if named else set()
    )
    return [v for v in asked if (p := _project(v[0])) is not None and (is_factory(p) or p in registered)]


@router.post("/runner/versions-in-use")
async def versions_in_use(body: VersionsInUseIn, request: Request, session: Session) -> VersionsInUseOut:
    """Name those of the given versions of the caller's projects that need a worker; 503 while Temporal cannot tell."""
    asked = list(dict.fromkeys((v.deployment, v.build_id) for v in body.versions))
    served = await _served(request, session, asked)
    connection: TemporalConnection = request.app.state.temporal
    settings = request.app.state.settings

    async def client_of(version: Version) -> Client:
        return await connection.client(deployment_namespace(settings.temporal, version[0]))

    try:
        found = await versions_needing_worker(client_of, served)
    except CANNOT_TELL as exc:
        detail = f"cannot ask Temporal: {exc or type(exc).__name__}"
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, detail) from exc
    return VersionsInUseOut(in_use=[WorkerVersion(deployment=d, build_id=b) for d, b in asked if (d, b) in found])
