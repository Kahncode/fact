"""
The GitHub runners part of a project's GitHub check (`POST /projects/{project}/github/check`).

For a project with a `github` pool (`docs/spec/github-runners.md`, GitHub runners), whether the App can
dispatch its runner workflow in the home: the installation grants `actions: write`, and the workflow file is on the
home's default branch. Each missing one is named in `problems`. Never the token.
"""

import httpx
from fact.api.github_errors import reason_of
from fact.api.project_home import HomeError, project_settings
from fact.api.projects import ref_of
from fact.core.github import GitHubApp, GitHubError
from fact.core.github.actions import WORKFLOWS_DIR, workflow_exists
from fact.core.models import Project, Repository
from fact.core.project_config import project_pools
from fact.core.settings import Settings
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

ACTIONS_WRITE = "write"


class GitHubRunnerCheck(BaseModel):
    pool: str
    repository: str  # the home, where each run's job is dispatched
    workflow: str  # `.github/workflows/<file>`
    branch: str  # the home's default branch, the only one whose runner workflow gets credentials
    actions_write: bool = False  # the App's installation grants `actions: write` (needed to dispatch)
    workflow_found: bool = False  # the runner workflow is on the default branch
    problems: list[str] = []  # each missing permission or file, or why it could not be checked


async def runner_check(
    settings: Settings, session: AsyncSession, project: Project, app: GitHubApp
) -> GitHubRunnerCheck | None:
    """Check what a `github` pool's dispatch needs; None when the project has none or its config is unreadable."""
    try:
        config = await project_settings(settings, ref_of(project), app)
    except HomeError:
        return None  # the Settings tab says why the config cannot be read
    pool = next((p for p in project_pools(project.name, config) if p.runner_workflow is not None), None)
    if pool is None or pool.runner_workflow is None:
        return None
    home = project.home_repo
    branch = await session.scalar(
        select(Repository.default_branch).where(
            Repository.project_id == project.id, func.lower(Repository.full_name) == home.lower()
        )
    )
    check = GitHubRunnerCheck(
        pool=pool.name, repository=home, workflow=f"{WORKFLOWS_DIR}/{pool.runner_workflow}", branch=branch or "main"
    )
    try:
        token = await app.installation_token(home)
        actions_write = token.permissions.get("actions") == ACTIONS_WRITE
        async with app.api_client(token.token) as client:
            found = await workflow_exists(client, home, pool.runner_workflow, check.branch)
    except (GitHubError, httpx.HTTPError) as exc:
        return check.model_copy(update={"problems": [f"cannot check {home}: {reason_of(exc)}"]})
    problems = []
    if not actions_write:
        problems.append(f"the GitHub App lacks the actions: write permission on {home}, needed to dispatch runs")
    if not found:
        problems.append(f"the runner workflow {check.workflow} is not on {home}'s default branch {check.branch}")
    return check.model_copy(update={"actions_write": actions_write, "workflow_found": found, "problems": problems})
