"""
Registering a new project (`docs/spec/onboarding.md`): its home read from GitHub, and its row.

New project (`POST /api/v1/projects`, `fact.api.routers.project_onboarding`) reads the home (`read_home`: the App
reaches it, may push and open PRs there, and it is not archived) and registers the project `onboarding` with the home as
its one repository and New project's choices (`register`, the home confirmed by the person registering it,
`fact.api.repository_confirmations`). Nothing runs for it: its setup is the person's own agent, from the prompt its page
gives, until its home's `.fact/` makes it active (`fact.api.onboarding_activation`).
"""

import httpx
from fact.api import organizations
from fact.api.project_home import HomeAccessError
from fact.api.repository_confirmations import confirm
from fact.core.enums import ProjectStatus
from fact.core.github import (
    GitHubAppConfigError,
    GitHubError,
    GitHubNotFoundError,
    split_full_name,
)
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import Project, Repository
from fact.core.onboarding import OnboardingChoices
from fact.core.settings import Settings
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

NEEDED = {"contents": "write", "pull_requests": "write"}  # what fact needs to push the branch and open the PR
HOME_ROLE = "home"  # the role of an onboarding project's one repository until its config names its own


async def read_home(settings: Settings, home: str) -> str:
    """
    Read the home through the GitHub App and return its default branch; `HomeAccessError` when no project can use it.

    The App must reach it, hold `NEEDED` there, and it must not be archived: said here, before anything is created.
    """
    owner, name = split_full_name(home)
    try:
        app = github_app.shared_app(settings)
        async with app.api_client(app.app_jwt()) as client:
            installation = (await client.get(f"/repos/{owner}/{name}/installation")).json()
        granted = installation.get("permissions") or {}
        if missing := sorted(k for k, v in NEEDED.items() if granted.get(k) != v):
            needs = ", ".join(f"{k}: {NEEDED[k]}" for k in missing)
            msg = f"the GitHub App may not push to {home} or open PRs there: grant it {needs}"
            raise HomeAccessError(msg)
        token = await app.installation_token(home)
        async with app.api_client(token.token) as client:
            body = (await client.get(f"/repos/{owner}/{name}")).json()
    except GitHubNotFoundError as exc:
        msg = f"the GitHub App cannot reach {home}: install it on the repository (or check the name)"
        raise HomeAccessError(msg) from exc
    except GitHubAppConfigError as exc:
        msg = f"the GitHub App is not configured: {exc}"
        raise HomeAccessError(msg) from exc
    except (GitHubError, httpx.HTTPError) as exc:
        msg = f"cannot read {home}: {exc}"
        raise HomeAccessError(msg) from exc
    if body.get("archived"):
        msg = f"{home} is archived: unarchive it on GitHub first"
        raise HomeAccessError(msg)
    return str(body.get("default_branch") or "main")


async def register(  # noqa: PLR0913 - the project's fields, each its own
    session: AsyncSession,
    settings: Settings,
    name: str,
    home: str,
    default_branch: str,
    *,
    choices: OnboardingChoices,
    user_id: int | None = None,
) -> Project:
    """
    Add the project `onboarding` with New project's `choices`, its home its one repository; not committed.

    The home is confirmed by its registration, by `user_id` (the person registering it, `admin` on it). Its organization is `_factory` in a dev environment, else `default` (`fact.api.organizations`).
    """
    organization = await organizations.for_new_project(session, settings, name)
    project = Project(
        name=name,
        home_repo=home,
        status=ProjectStatus.ONBOARDING,
        organization=organization,
        onboarding_choices=choices.model_dump(mode="json"),
    )
    session.add(project)
    await session.flush()
    row = Repository(project_id=project.id, full_name=home, role=HOME_ROLE, default_branch=default_branch)
    confirm(row, user_id)
    session.add(row)
    return project
