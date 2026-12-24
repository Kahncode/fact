"""
`POST /api/v1/runner/upgrade/served`: a runner serves the API's version, so its projects' upgrade moves on.

A runner says it every `upgrade.poll_seconds` with its pool tokens, once its newest worker is through its start
(`fact.cli.upgrade_served`), naming the factory SHA it serves; one that is not the API's changes nothing.
After the response, the breaking upgrade in progress moves on (`fact.api.breaking_upgrade.advance`), then the projects
of its pools whose current version, asked of Temporal, is the API's: their runs past the drain limit stop and the
stopped ones' tasks start again (`fact.api.upgrade_restarts.serve`), each once however many runners call.
"""

from fact.api import breaking_upgrade, upgrade_restarts
from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import caller_pools
from fact.core.pools import pool_owner
from fastapi import APIRouter, BackgroundTasks, Request, Response, status
from pydantic import BaseModel, Field
from starlette.datastructures import State

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(pool=True)])


class ServedIn(BaseModel):
    factory_sha: str = Field(pattern=r"^[0-9a-f]{40}$")  # the version its newest worker serves, through its start


async def _move_on(state: State, projects: list[str]) -> None:
    await breaking_upgrade.advance(state)
    await upgrade_restarts.serve(state, projects)


@router.post("/runner/upgrade/served", status_code=status.HTTP_204_NO_CONTENT)
async def served(body: ServedIn, request: Request, background: BackgroundTasks) -> Response:
    """Move on the upgrade of the projects of the runner's pools, after the response."""
    projects = sorted({pool_owner(pool) for pool in caller_pools(request)})
    state = request.app.state
    if body.factory_sha == state.factory_version[0]:
        background.add_task(_move_on, state, projects)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
