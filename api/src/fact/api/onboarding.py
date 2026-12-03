"""
Onboarding a project (`docs/spec/12-integrations.md`, Onboarding a project): its task, its home, its PRs, activating it.

New project (`POST /api/v1/projects`, `fact.api.routers.project_onboarding`) registers the project `onboarding` with
its home as its one repository (its default branch read from GitHub, nothing of its `.fact/` read), opens the factory
project's internal task `fact:_factory/onboard-<name>` (`open_task`: work type `onboard`, the new project its subject)
and starts it as Run now does. A task left closed by an earlier onboarding of the same name (abandoned) is opened
again, so the name can be onboarded again; its runs keep counting from the earlier ones.

`activate` makes the project `active` with the repositories its home's `.fact/project.yaml` names, once one of the
project's admins is `admin` on each of them on GitHub (`fact.api.repository_admins`); the `onboard` workflow calls it
once its PR merged. Abandon closes the onboarding PRs a run of the task left open (`open_prs`,
`close_prs`), closes the task as not planned and deletes the project.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from fact.api import organizations
from fact.api.internal_tasks import create_internal_task
from fact.api.mirror.compute import refresh
from fact.api.mirror.store import find
from fact.api.project_home import HomeAccessError, project_settings
from fact.api.projects import ref_of, set_repositories
from fact.api.repository_admins import check_listed
from fact.core.enums import ChangeSetState, OutputType, ProjectStatus
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.github import GitHubAppConfigError, GitHubError, GitHubNotFoundError, split_full_name
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import MirroredTask, Project, Repository, Run, RunOutputRow
from fact.core.onboarding import OnboardingChoices
from fact.core.settings import Settings
from fact.core.tasks import internal_key
from fact.core.types import CHANGE_SET_KEY
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

ONBOARD = "onboard"  # the onboarding task's work type, which the factory's `onboard` workflow serves
HOME_ROLE = "home"  # the role of an onboarding project's one repository until its config names its own


def task_key(project: str) -> str:
    """Return the key of the project's onboarding task, `fact:_factory/onboard-<project>`."""
    return internal_key(FACTORY_PROJECT, f"{ONBOARD}-{project}")


def task_body(project: str, home: str) -> str:
    """Return the onboarding task's body, written from the person's request."""
    return (
        f"Onboard the project `{project}`, whose home repository is `{home}`: make its `.fact/` (the project's config,"
        " workflows and prompts) valid on the home's default branch through an onboarding PR, then activate the"
        " project once that PR is merged."
    )


async def home_default_branch(settings: Settings, home: str) -> str:
    """Read the home's default branch through the GitHub App; `HomeAccessError` when it cannot be read."""
    owner, name = split_full_name(home)
    try:
        app = github_app.shared_app(settings)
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
    return str(body.get("default_branch") or "main")


async def register(session: AsyncSession, settings: Settings, name: str, home: str, default_branch: str) -> Project:
    """
    Add the project `onboarding`, its home its one repository (its workspace while it onboards); not committed.

    Its organization is `_factory` in a dev environment, else `default` (`fact.api.organizations`).
    """
    organization = await organizations.for_new_project(session, settings, name)
    project = Project(name=name, home_repo=home, status=ProjectStatus.ONBOARDING, organization=organization)
    session.add(project)
    await session.flush()
    session.add(Repository(project_id=project.id, full_name=home, role=HOME_ROLE, default_branch=default_branch))
    return project


async def open_task(session: AsyncSession, project: str, home: str) -> MirroredTask:
    """Create the project's onboarding task in the factory project, or open again the one an abandon closed; commit."""
    key, body = task_key(project), task_body(project, home)
    title = f"Onboard {project}"
    row = await find(session, key)
    if row is None or row.minimal:
        return await create_internal_task(
            session, FACTORY_PROJECT, f"{ONBOARD}-{project}", title=title, body=body, work_type=ONBOARD, subject=project
        )
    row.title, row.body, row.subject, row.work_type = title, body, project, ONBOARD
    row.state, row.close_reason, row.closed_at = "open", None, None
    row.synced_at = datetime.now(UTC)
    await refresh(session)
    await session.commit()
    log.info("onboarding_task_reopened", task_key=key)
    return row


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


async def activate(settings: Settings, session: AsyncSession, project: Project) -> None:
    """
    Make the project `active` with the repositories its home's `.fact/project.yaml` names, and commit.

    `HomeError` when the file cannot be read or is invalid, `UnadministeredError` when it lists a repository none of
    the project's admins administers, `AccessUnresolvedError` or `GitHubAppConfigError` when GitHub cannot say: the
    project stays as it is. Again on an active project, it records its repositories again.
    """
    config = await project_settings(settings, ref_of(project))
    await check_listed(session, github_app.shared_app(settings), project, config.repositories)
    names = {r.full_name for r in config.repositories}
    await session.execute(
        delete(Repository).where(Repository.project_id == project.id, Repository.full_name.not_in(names))
    )
    await set_repositories(session, project, config.repositories)
    project.status = ProjectStatus.ACTIVE
    await session.commit()
    log.info("project_activated", project=project.name, repositories=sorted(names))


async def chosen_repositories(session: AsyncSession, run: Run, data: dict) -> list[str]:
    """
    Return the other repositories a gate answer of an onboarding run chooses (`OnboardingChoices.repositories`).

    Empty for any other run, and for choices that do not parse, which the workflow refuses and asks again; the subject's
    home is left out, its `admin` checked at registering.
    """
    task = await find(session, run.task_key)
    if task is None or task.work_type != ONBOARD or task.subject is None or not data:
        return []
    try:
        choices = OnboardingChoices.model_validate(data)
    except ValueError:
        return []
    home = await session.scalar(select(Project.home_repo).where(func.lower(Project.name) == task.subject.lower()))
    names = (r.full_name for r in choices.repositories)
    return list(dict.fromkeys(n for n in names if home is None or n.lower() != home.lower()))
