"""
A read token of a project's base (`extends: {repo, ref}`) for a runner of its pools: `runner` routes only.

`POST /api/v1/runner/projects/{project}/base-token` mints an installation token reaching only the base, with
`contents: read`, and only through the App installation of the project's home's own account: a base the App reaches
only through another account's installation, or not at all, is refused (403), so a project never reads another
account's private repository through fact (`docs/spec/06-workflow-authoring.md`, Shared workflows: `extends`). A public
base needs no token: the runner asks only once git was refused without one (`fact.worker.bases`). Only a pool token of
one of the project's pools passes (403 otherwise, the factory project included); 503 while the API has no GitHub App.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.deps import get_session
from fact.api.projects import registered_ref
from fact.api.routers.runner_projects import own_project
from fact.core.github import GitHubAppConfigError, GitHubError, GitHubNotFoundError
from fact.core.github import app as github_app
from fact.core.github.run_access import PERMISSIONS
from fact.core.logging import get_logger
from fact.core.project_extends import REPOSITORY
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(pool=True)])

Session = Annotated[AsyncSession, Depends(get_session)]
log = get_logger(__name__)


class BaseTokenIn(BaseModel):
    repository: str = Field(pattern=REPOSITORY, max_length=200)  # the base's `owner/name`


class BaseTokenOut(BaseModel):
    token: str
    expires_at: datetime
    repository: str


def _refused(repository: str) -> HTTPException:
    msg = (
        f"fact reads the base {repository} only through the GitHub App installation of the home's own account, "
        "which does not reach it"
    )
    return HTTPException(HTTPStatus.FORBIDDEN, msg)


@router.post("/runner/projects/{project}/base-token")
async def base_token(project: str, body: BaseTokenIn, request: Request, session: Session) -> BaseTokenOut:
    """Mint a read token of a project's base, through its home's own account's installation only."""
    await own_project(request, session, project)
    ref = await registered_ref(session, project)
    if ref is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown project: {project}")
    try:
        app = github_app.shared_app(request.app.state.settings)
    except GitHubAppConfigError as exc:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, str(exc)) from exc
    try:
        home, base = await app.installation(ref.home), await app.installation(body.repository)
    except GitHubNotFoundError as exc:
        raise _refused(body.repository) from exc
    except GitHubError as exc:
        raise HTTPException(HTTPStatus.BAD_GATEWAY, f"cannot read the App's installations: {exc}") from exc
    if base.id != home.id:
        log.warning("base_token_refused", project=project, base=body.repository, account=base.account)
        raise _refused(body.repository)
    try:
        token = await app.repositories_token([body.repository], PERMISSIONS["read"])
    except GitHubError as exc:
        raise HTTPException(HTTPStatus.BAD_GATEWAY, f"GitHub refused the token: {exc}") from exc
    return BaseTokenOut(token=token.token, expires_at=token.expires_at, repository=body.repository)
