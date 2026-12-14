"""
Onboarding a project (`docs/spec/12-integrations.md`, Onboarding a project): its task, its home, its PRs, activating it.

New project (`POST /api/v1/projects`, `fact.api.routers.project_onboarding`) registers the project `onboarding` with
its home as its one repository (its default branch read from GitHub, nothing of its `.fact/` read), opens the factory
project's internal task `fact:_factory/onboard-<name>` (`open_task`: work type `onboard`, the new project its subject,
New project's choices stored on it, which every run of it takes) and starts it as Run now does. A task left closed by an earlier onboarding of the same name (abandoned) is opened
again, so the name can be onboarded again; its runs keep counting from the earlier ones.

`register` records the home confirmed by the person registering it (`fact.api.repository_confirmations`). `activate`
makes the project `active` with every repository its home's `.fact/project.yaml` names, the home confirmed and each
other one waiting for an admin of it to confirm it, and creates fact's labels on its task repository when its tasks are
GitHub issues (`create_labels`, Settings' label sync); the `onboard` workflow calls it once its PR merged. Abandon closes the onboarding PRs a run of the task left open (`open_prs`,
`close_prs`), closes the task as not planned and deletes the project.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from fact.api import analytics_tasks, organizations
from fact.api.internal_tasks import create_internal_task
from fact.api.mirror.compute import refresh
from fact.api.mirror.store import find
from fact.api.project_home import HomeAccessError, project_settings
from fact.api.projects import ref_of, set_repositories
from fact.api.repository_confirmations import confirm
from fact.core.enums import ChangeSetState, OutputType, ProjectStatus
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.github import (
    GitHubAppConfigError,
    GitHubError,
    GitHubNotFoundError,
    LabelAction,
    split_full_name,
    sync_labels,
)
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import Project, Repository, Run, RunOutputRow
from fact.core.onboarding import OnboardingChoices
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import internal_key
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

ONBOARD = "onboard"  # the onboarding task's work type, which the factory's `route` hook sends to its `onboard` workflow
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


async def open_task(session: AsyncSession, project: str, home: str, choices: OnboardingChoices) -> MirroredTask:
    """
    Create the project's onboarding task in the factory project, or open again the one an abandon closed; commit.

    New project's `choices` are stored on it (replacing an abandoned onboarding's), for every run of it to take.
    """
    key, body = task_key(project), task_body(project, home)
    title = f"Onboard {project}"
    row = await find(session, key)
    if row is None or row.minimal:
        row = await create_internal_task(
            session, FACTORY_PROJECT, f"{ONBOARD}-{project}", title=title, body=body, work_type=ONBOARD, subject=project
        )
    else:
        row.title, row.body, row.subject, row.work_type = title, body, project, ONBOARD
        row.state, row.close_reason, row.closed_at = "open", None, None
        row.synced_at = datetime.now(UTC)
        await refresh(session)
        log.info("onboarding_task_reopened", task_key=key)
    row.onboarding_choices = choices.model_dump(mode="json")
    await session.commit()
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

    The home is confirmed (by its registration); every other repository is recorded as it is, a new one waiting for an
    admin of it to confirm it: no run gets a token for it until then. `HomeError` when the file cannot be read or is
    invalid: the project stays as it is. Again on an active project, it records its repositories again.
    """
    config = await project_settings(settings, ref_of(project))
    names = {r.full_name for r in config.repositories}
    await session.execute(
        delete(Repository).where(Repository.project_id == project.id, Repository.full_name.not_in(names))
    )
    await set_repositories(session, project, config.repositories)
    if project.status != ProjectStatus.ACTIVE:  # its first activation, the onboarding funnel's end
        task = await find(session, task_key(project.name))
        await analytics_tasks.project_activated(session, project, task.onboarding_choices if task else None)
    project.status = ProjectStatus.ACTIVE
    await session.commit()
    log.info("project_activated", project=project.name, repositories=sorted(names))
    if config.task_source is not None:
        await create_labels(settings, config.task_source.repo)


async def create_labels(settings: Settings, repo: str) -> None:
    """
    Create fact's labels on the task repository, as Settings' Sync labels does, once the project is active.

    A failure only logs: the project is active already, and Settings' Repository setup syncs them again.
    """
    try:
        app = github_app.shared_app(settings)
        token = await app.installation_token(repo)
        async with app.api_client(token.token) as client:
            changes = await sync_labels(client, repo)
    except (GitHubAppConfigError, GitHubError, httpx.HTTPError) as exc:
        log.warning("onboarding_labels_not_created", repo=repo, error=str(exc))
        return
    log.info("onboarding_labels_created", repo=repo, created=sum(c.action is LabelAction.CREATED for c in changes))
