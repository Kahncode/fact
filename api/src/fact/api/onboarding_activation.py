"""
A project goes live once its home's default branch holds a valid `.fact/project.yaml` (`docs/spec/onboarding.md`).

That file is the whole rule: not which PR brought it, nor who merged it. A home that had one when New project registered
it, the PR the person's agent opened merged and a file pushed by hand all make the project `active` the same way. Three callers ask:

- New project, right after registering it (`activate_if_ready`);
- a webhook `push` to the home's default branch (`fact.api.webhooks.dispatch`), so the page moves on at once;
- each task sync pass, for every onboarding project (`activate_waiting`), which recovers a lost delivery.

Valid means that the API reads and parses it and its `fact` range includes this version. A workflow of it that does not
load is a refused version, as for any active project.

Once live, its `.fact/schedules/` is read at once, whatever its task tracker (`fact.api.schedule_reads`); a failure
there leaves it live, for the next sync pass to read.

`activate` records the repositories the file names, the home confirmed and each other one waiting for an admin of it to
confirm it, and creates fact's labels on the task repository when the tasks are GitHub issues (`create_labels`). Such a
project's first sync is requested in the transaction that makes it active (`fact.api.sync.first_sync`): the sync
service reads its issues within seconds, then fills its pool.
"""

from collections.abc import Collection
from datetime import UTC, datetime
from typing import NamedTuple

import httpx
from fact.api import analytics_tasks
from fact.api.project_home import HomeConfigError, HomeError, HomeNoConfigError, project_settings
from fact.api.projects import is_onboarding, ref_of, set_repositories
from fact.api.schedule_reads import read_now
from fact.api.sync import first_sync
from fact.api.temporal_namespaces import ensure_namespace
from fact.core.enums import ProjectStatus
from fact.core.github import GitHubAppConfigError, GitHubError, LabelAction, sync_labels
from fact.core.github import app as github_app
from fact.core.github.pages import GitHubListTooLongError
from fact.core.logging import get_logger
from fact.core.models import Project, Repository
from fact.core.onboarding import OnboardingChoices
from fact.core.project_config import ProjectConfig, incompatible
from fact.core.settings import Settings
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)


async def _valid_config(settings: Settings, project: Project) -> ProjectConfig:
    """Read the home's `.fact/project.yaml`; `HomeError` when it is missing, invalid or for another fact version."""
    config = await project_settings(settings, ref_of(project))
    if (mismatch := incompatible(config)) is not None:
        raise HomeConfigError(str(mismatch))
    return config


class HomeProblem(NamedTuple):
    """What keeps an onboarding project from going live, told apart by who can fix it; both None: no file yet."""

    config: str | None = None  # the `.fact/project.yaml` pushed is wrong: the project's to fix
    access: str | None = None  # fact could not read the home (GitHub failed, the App is not there): says nothing of it


async def home_problem(settings: Settings, project: Project) -> HomeProblem:
    """Read the home and return what is wrong with its `.fact/project.yaml`, or why it could not be read."""
    try:
        await _valid_config(settings, project)
    except HomeNoConfigError:
        return HomeProblem()
    except HomeConfigError as exc:
        return HomeProblem(config=str(exc))
    except HomeError as exc:
        return HomeProblem(access=str(exc))
    return HomeProblem()


async def activate(settings: Settings, session: AsyncSession, project: Project) -> None:
    """Make the project `active` with the repositories its `.fact/project.yaml` names, and commit; else `HomeError`."""
    config = await _valid_config(settings, project)
    names = {r.full_name for r in config.repositories}
    await session.execute(
        delete(Repository).where(Repository.project_id == project.id, Repository.full_name.not_in(names))
    )
    await set_repositories(session, project, config.repositories)
    choices = OnboardingChoices.stored(project.onboarding_choices)
    await analytics_tasks.project_activated(session, project, choices.model_dump(mode="json"))
    project.status = ProjectStatus.ACTIVE
    first_sync.request(project, config, datetime.now(UTC))  # its issues, read by the sync service within seconds
    await session.commit()
    log.info("project_activated", project=project.name, repositories=sorted(names))
    if config.task_source is not None:
        await create_labels(settings, config.task_source.repo)


async def activate_if_ready(state: State, session: AsyncSession, project: Project) -> bool:
    """Make an onboarding project `active` if its home holds a valid `.fact/project.yaml` now; whether it did."""
    if not is_onboarding(project):
        return False
    try:
        await activate(state.settings, session, project)
    except HomeError as exc:
        log.debug("project_not_ready", project=project.name, reason=str(exc))
        return False
    await ensure_namespace(state.temporal, state.settings, project.name)  # its first runs'
    await read_now(state, ref_of(project))  # its scheduled tasks, without waiting for the next sync pass
    return True


async def activate_waiting(state: State, names: list[str] | None = None, *, skip: Collection[str] = ()) -> list[str]:
    """Make `active` every onboarding project (or those of `names`) not in `skip` whose home is ready; their names."""
    query = select(Project).where(Project.status == ProjectStatus.ONBOARDING, Project.name.not_in(skip))
    query = query.order_by(Project.id)
    if names is not None:
        query = query.where(Project.name.in_(names))
    async with state.sessions() as session:
        projects = list(await session.scalars(query))
        return [project.name for project in projects if await activate_if_ready(state, session, project)]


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
    except (GitHubAppConfigError, GitHubError, GitHubListTooLongError, httpx.HTTPError) as exc:
        log.warning("onboarding_labels_not_created", repo=repo, error=str(exc))
        return
    log.info("onboarding_labels_created", repo=repo, created=sum(c.action is LabelAction.CREATED for c in changes))
