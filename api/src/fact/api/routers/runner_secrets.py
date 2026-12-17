"""
The secrets a runner's projects need on it, by name, for `fact runner join` to ask for: `runner` routes only.

`GET /api/v1/runner/projects/{project}/secrets` reads them from the project's workflow code (`fact.api.harness_secrets`),
for a project of the caller's pools alone (403 otherwise). A project with no workflow of its own yet (being onboarded,
or taking fact's stock ones) needs the stock ones'. One the code builds is missed here, and named in the runner's
heartbeat once it loads the project. Never a value: fact stores none.
"""

from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import caller_pools
from fact.api.deps import get_session
from fact.api.harness_secrets import CLAUDE_CODE_TOKEN
from fact.api.routers.project_settings import get_project_workflows
from fact.core.pools import pool_owner
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(pool=True)])

Session = Annotated[AsyncSession, Depends(get_session)]


class RunnerSecrets(BaseModel):
    secrets: list[str]  # names only, never a value


@router.get("/runner/projects/{project}/secrets")
async def runner_secrets(project: str, request: Request, session: Session) -> RunnerSecrets:
    """Name the secrets a project of the caller's pools needs on its runner."""
    if project not in {pool_owner(p) for p in caller_pools(request)}:
        raise HTTPException(HTTPStatus.FORBIDDEN, f"this pool token is not one of project {project}")
    found = await get_project_workflows(project, request, session)
    return RunnerSecrets(secrets=found.secrets or [CLAUDE_CODE_TOKEN])
