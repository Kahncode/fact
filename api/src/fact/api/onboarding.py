"""
Setting up a new project (`docs/spec/onboarding.md`): its home read from GitHub, its row, its setup task, its PRs.

New project (`POST /api/v1/projects`, `fact.api.routers.project_onboarding`) reads the home (`read_home`: the App
reaches it, may push and open PRs there, and it is not archived), registers the project `onboarding` with the home as its
one repository (`register`, confirmed by the person registering it, `fact.api.repository_confirmations`) and, unless the
home's `.fact/` already makes it active (`fact.api.onboarding_activation`), opens its setup task and starts it.

The setup task is the project's AI edit (`fact.api.ai_edit`): an edit session task of the factory project
(`fact:_factory/edit-<n>`) whose workflow is `onboard` and which holds New project's choices and the project's name
(`create_setup_task`, `fact.core.onboarding.onboarded_project`). So reading it, resuming its draft, continuing its open PR and discarding it are AI
edit's. Abandon closes the PRs its runs left open (`open_prs`, `close_prs`).
"""

from dataclasses import dataclass

import httpx
from fact.api import organizations
from fact.api.project_home import HomeAccessError
from fact.api.repository_confirmations import confirm
from fact.core.enums import ChangeSetState, OutputType, ProjectStatus
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.github import (
    GitHubAppConfigError,
    GitHubError,
    GitHubNotFoundError,
    split_full_name,
)
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import Project, Repository, Run, RunOutputRow
from fact.core.onboarding import ONBOARDED_PROJECT, OnboardingChoices
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import func, select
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
    session: AsyncSession, settings: Settings, name: str, home: str, default_branch: str, *, user_id: int | None = None
) -> Project:
    """
    Add the project `onboarding`, its home its one repository (its workspace while it onboards); not committed.

    The home is confirmed by its registration, by `user_id` (the person registering it, `admin` on it). Its organization is `_factory` in a dev environment, else `default` (`fact.api.organizations`).
    """
    organization = await organizations.for_new_project(session, settings, name)
    project = Project(name=name, home_repo=home, status=ProjectStatus.ONBOARDING, organization=organization)
    session.add(project)
    await session.flush()
    row = Repository(project_id=project.id, full_name=home, role=HOME_ROLE, default_branch=default_branch)
    confirm(row, user_id)
    session.add(row)
    return project


async def setup_choices(session: AsyncSession, project: str) -> OnboardingChoices:
    """Return New project's choices, from the project's newest setup task, closed or not."""
    query = (
        select(MirroredTask.onboarding_choices)
        .where(MirroredTask.project == FACTORY_PROJECT, MirroredTask.onboarding_choices.is_not(None))
        .where(func.lower(MirroredTask.onboarding_choices[ONBOARDED_PROJECT].as_string()) == project.lower())
        .order_by(MirroredTask.id.desc())
        .limit(1)
    )
    return OnboardingChoices.stored(await session.scalar(query))


@dataclass(frozen=True)
class OpenPR:
    repo: str
    number: int
    url: str


async def open_prs(session: AsyncSession, key: str) -> list[OpenPR]:
    """Return the PRs of the change sets the task's runs left open: the onboarding PR."""
    query = (
        select(RunOutputRow.data)
        .join(Run, Run.id == RunOutputRow.run_id)
        .where(func.lower(Run.task_key) == key.lower())
        .where(RunOutputRow.key == CHANGE_SET_KEY, RunOutputRow.output_type == OutputType.CHANGE_SET)
        .where(RunOutputRow.state == ChangeSetState.OPEN)
    )
    found: dict[tuple[str, int], OpenPR] = {}
    for data in await session.scalars(query):
        for pr in (data or {}).get("prs", []):
            if isinstance(pr, dict) and "repo" in pr and "number" in pr:
                found[(pr["repo"], int(pr["number"]))] = OpenPR(pr["repo"], int(pr["number"]), str(pr.get("url", "")))
    return list(found.values())


async def close_prs(settings: Settings, prs: list[OpenPR]) -> tuple[list[OpenPR], list[str]]:
    """Close each PR on GitHub through the App; return those closed and what could not be, for the person."""
    closed: list[OpenPR] = []
    errors: list[str] = []
    for pr in prs:
        owner, name = split_full_name(pr.repo)
        try:
            app = github_app.shared_app(settings)
            token = await app.installation_token(pr.repo)
            async with app.api_client(token.token) as client:
                await client.patch(f"/repos/{owner}/{name}/pulls/{pr.number}", json={"state": "closed"})
        except (GitHubAppConfigError, GitHubError, httpx.HTTPError) as exc:
            errors.append(f"cannot close {pr.repo}#{pr.number}: {exc}")
            continue
        closed.append(pr)
        log.info("onboarding_pr_closed", repo=pr.repo, number=pr.number)
    return closed, errors
