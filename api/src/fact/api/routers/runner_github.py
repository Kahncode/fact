"""
GitHub for runners (`docs/spec/secrets.md`, Credentials stay where they belong): the App's key stays with the API.

`POST /api/v1/runner/runs/{id}/github-token` (`runner`) mints an installation token reaching only the repositories the
caller names, each one of the run's project (`repositories` in its `.fact/project.yaml` the API admitted,
`fact.api.repository_confirmations.admitted`; a project's onboarding, a factory run: the project it sets up, which its
workspace holds), with `read`, `write`, `control`, `merge` or `rerun` permissions (`fact.core.github.run_access`; 403 when the App's
installation lacks one, such as `actions: write` for `rerun`, which GitHub refuses with a 422); a `control`
or `merge` token, a project run's control activities', may also reach the project's task repository once it is
confirmed. A `write` token is minted for that one push and never reused, since the runner revokes it as soon as the
push ends (`fact.worker.git_push`); the others are shared while fresh. It is granted only for an active run (409 once
it has ended; a `control` or `merge` token for `run_tokens.ENDED_GRACE` after, for the bookkeeping of its end) of the
caller's pool (403 for a pool token of another pool, `fact.api.auth.scope`), or the caller's own run with a run token
(a GitHub runners job's or a project run's control activities', `fact.api.auth.run_tokens`; 403 for another run). `GET /api/v1/runner/github-identity` (`runner`) is the App's bot
user, which the runner's clones commit as: no run's data, so a run token gets it too. A dry run (`runs.dry`) gets no
token but a pool token's `read`, which refreshes the runner's repository cache (`refuse_dry`). A chat prepared while
its person types has no run yet: its reserved run id gets `read` alone, from a pool token of its project's pool, while
it may still be taken (`fact.core.prepared_sessions`), for its clones.
An onboarding run, while the `.fact/project.yaml` of the project it sets up is missing or invalid (it writes it), gets
that project's home alone, so it can write the file. 503 while the API has no GitHub App or cannot read the config otherwise.
"""

from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated

from fact.api.auth import RUNNER, run_tokens
from fact.api.auth.policy import runner
from fact.api.auth.scope import caller_run, require_member_pool, require_run_pool
from fact.api.deps import get_session
from fact.api.mirror import store as mirror_store
from fact.api.pools import project_config
from fact.api.project_home import HomeConfigError, HomeError
from fact.api.projects import ref_of
from fact.api.repository_confirmations import confirmed_names
from fact.core.builtin_workflows import EDIT_WORKFLOW
from fact.core.enums import RunStatus
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.github import app as github_app
from fact.core.github.run_access import CONTROL_ACCESS, PERMISSIONS, Access
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.onboarding import onboarded_project
from fact.core.prepared_session_models import PreparedSession
from fact.core.prepared_sessions import DISCARD_MARGIN, PREPARED_TTL
from fact.core.tasks import is_internal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
MAX_REPOSITORIES = 50
log = get_logger(__name__)


class GitHubTokenIn(BaseModel):
    access: Access  # `read`: every command; `write`: the push alone; `control`, `merge`: control activities
    repositories: list[str] = Field(min_length=1, max_length=MAX_REPOSITORIES)  # `owner/repo`, the run's


class GitHubTokenOut(BaseModel):
    token: str
    expires_at: datetime
    repositories: list[str]
    permissions: dict[str, str]


class GitHubIdentityOut(BaseModel):
    name: str  # `<slug>[bot]`
    email: str  # its noreply address


def _app(request: Request) -> github_app.GitHubApp:
    try:
        return github_app.shared_app(request.app.state.settings)
    except GitHubAppConfigError as exc:
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, str(exc)) from exc


async def _run_repositories(request: Request, session: AsyncSession, run_id: str, access: Access) -> set[str]:
    """Return the repositories of an active run of the caller's pool, lowercased; refuse any other run."""
    run = await session.get(Run, run_id)
    if run is None:
        return await _prepared_repositories(request, session, run_id, access)
    await require_run_pool(request, session, run)
    refuse_dry(request, run, access)
    if run.status == RunStatus.FINISHED and not (
        access in CONTROL_ACCESS and run_tokens.live(run.status, run.ended_at, datetime.now(UTC))
    ):
        raise HTTPException(HTTPStatus.CONFLICT, f"run {run_id} has ended: it gets no GitHub token")
    project = await _workspace_project(session, run)
    if project is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown project of run {run_id}")
    home_only = project.id != run.project_id or run.built_in  # a setup or a built-in run (AI edit) may fix the file
    return await _project_repositories(request, session, project, access, factory_run=home_only)


async def _prepared_repositories(request: Request, session: AsyncSession, run_id: str, access: Access) -> set[str]:
    """
    Return the repositories of a chat prepared under `run_id`, before its run exists (`fact.core.prepared_sessions`).

    Read only, and only while it may still be prepared, for its project's pool: its runner clones them.
    """
    row = await session.get(PreparedSession, run_id)
    if row is None or caller_run(request) is not None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown run: {run_id}")
    if access != "read" or datetime.now(UTC) - row.created_at.replace(tzinfo=UTC) > PREPARED_TTL + DISCARD_MARGIN:
        raise HTTPException(HTTPStatus.CONFLICT, f"prepared run {run_id} gets no {access} GitHub token")
    project = await session.scalar(select(Project).where(Project.name == row.project))
    await require_member_pool(request, project)
    if project is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Unknown project of run {run_id}")
    return await _project_repositories(request, session, project, access, factory_run=row.workflow == EDIT_WORKFLOW)


async def _project_repositories(
    request: Request, session: AsyncSession, project: Project, access: Access, *, factory_run: bool
) -> set[str]:
    """
    Return the project's repositories a run token may reach.

    `factory_run`: a run that may write the project's config, a factory run on it (onboarding) or a built-in one (AI
    edit), which gets its registered home alone while that config does not read.
    """
    ref = ref_of(project)
    try:
        config = await project_config(request.app.state.settings, ref)
    except HomeError as exc:
        # a project's onboarding or AI edit is what writes this file: its registered home needs no config to trust
        if isinstance(exc, HomeConfigError) and factory_run:
            return {ref.home.lower()}
        raise HTTPException(HTTPStatus.SERVICE_UNAVAILABLE, f"cannot read the project's settings: {exc}") from exc
    names = {repo.full_name.lower() for repo in config.repositories}
    if access in CONTROL_ACCESS and config.task_source is not None:  # its issues: reports, follow-ups, plans
        names.add(config.task_source.repo.lower())
    # only what the API admitted: a version the control worker refused grants nothing, whatever its home lists
    known = await confirmed_names(session, ref)
    return names if known is None else names & known


def refuse_dry(request: Request, run: Run, access: Access) -> None:
    """
    Refuse (403) every GitHub token of a dry run (`fact.core.dry_run`) but a pool token's `read`.

    Its run token gets none, `read` included, so its control activities reach no GitHub, and a pool token no `write`,
    `control` or `merge`, so nothing pushes, comments, labels or merges even if a step ignores dry mode. The runner's
    own `read` refreshes its repository cache, which the dry clone is made from; no command of the run gets it
    (`WorkspaceHandle.dry`).
    """
    if not run.dry:
        return
    if caller_run(request) is not None or access != "read":
        raise HTTPException(HTTPStatus.FORBIDDEN, f"run {run.id} is a dry run: it gets no {access} GitHub token")


async def _workspace_project(session: AsyncSession, run: Run) -> Project | None:
    """Return the project whose repositories the run's workspace holds: the one an onboarding sets up, else its own."""
    task = await mirror_store.find(session, run.task_key) if is_internal(run.task_key) else None
    onboarded = onboarded_project(task.onboarding_choices) if task is not None else None
    if onboarded is not None:
        return await session.scalar(select(Project).where(func.lower(Project.name) == onboarded.lower()))
    return await session.get(Project, run.project_id)


@router.post("/runner/runs/{run_id}/github-token", dependencies=[RUNNER, runner(run=True)])
async def github_token(run_id: str, body: GitHubTokenIn, request: Request, session: Session) -> GitHubTokenOut:
    """Mint a token reaching only the named repositories of the run, with `read` or `write` permissions."""
    allowed = await _run_repositories(request, session, run_id, body.access)
    if outside := sorted(name for name in body.repositories if name.lower() not in allowed):
        raise HTTPException(HTTPStatus.FORBIDDEN, f"not a repository of the run's project: {', '.join(outside)}")
    app = _app(request)
    permissions = PERMISSIONS[body.access]
    try:
        token = await app.repositories_token(body.repositories, permissions, fresh=body.access == "write")
    except GitHubError as exc:
        log.warning("runner_github_token_failed", run_id=run_id, error=str(exc))
        if exc.status_code == HTTPStatus.UNPROCESSABLE_ENTITY:  # a permission the installation was not granted
            detail = f"the GitHub App lacks a permission of {body.access} access ({permissions}): {exc}"
            raise HTTPException(HTTPStatus.FORBIDDEN, detail) from exc
        raise HTTPException(HTTPStatus.BAD_GATEWAY, f"GitHub refused the token: {exc}") from exc
    return GitHubTokenOut(
        token=token.token, expires_at=token.expires_at, repositories=body.repositories, permissions=permissions
    )


@router.get("/runner/github-identity", dependencies=[RUNNER, runner(run=True)])
async def github_identity(request: Request) -> GitHubIdentityOut:
    """Return the App's bot user, the author of the runner's commits."""
    try:
        bot = await _app(request).bot_identity()
    except GitHubError as exc:
        raise HTTPException(HTTPStatus.BAD_GATEWAY, f"cannot read the App's bot user: {exc}") from exc
    return GitHubIdentityOut(name=bot.name, email=bot.email)
