"""
Find an internal task to start (`fact.api.run_start`): its mirror row, its body, and its subject's repositories.

An onboarding subject's are its registered rows; an AI edit's subject, and an experiment's analysis's, is its home
alone, from its registered row, nothing of its `.fact/` read (it may be refused). A gate's chat's subject is the gated
run's project, with all its repositories, checked out on the gated run's branch (`gated_run`); it runs on its subject's
pool, but a factory run's (onboarding's: its subject has no `.fact/project.yaml` nor a runner yet) runs on the
factory's, where its gated run runs (`FoundTask.factory_pool`). So does an AI edit whose subject's config does not parse
or validate: such a project has no pool to connect a runner to, so the edit that fixes it cannot wait for one. An
onboarding project's edit is its setup, a plain factory run: it works for no project, so the factory's pool runs it and
the factory pays for it (`docs/spec/onboarding.md`).
"""

from fact.api.mirror.internal import task_of
from fact.api.mirror.store import find
from fact.api.pools import read_member
from fact.api.project_home import HomeError
from fact.api.project_schedules import read_prompt
from fact.api.run_start import FoundTask, StartError, Subject, run_number
from fact.api.task_ref import TaskCheck, TaskReadError, project_files
from fact.core.config_files import ConfigError
from fact.core.enums import ProjectStatus
from fact.core.factory_project import is_factory
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.logging import get_logger
from fact.core.models import Project, Repository, Run
from fact.core.project_config import RepositoryConfig
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import branch_name, gate_of_chat, is_analyze_task, is_edit_task, parse_key
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)

HOME_ROLE = "home"  # an AI edit's one repository, its subject's home, when its config does not say its role
DEFAULT_BRANCH = "main"  # its default branch when neither its registered row nor its config says


async def _internal_body(settings: Settings, ref: ProjectRef, row: MirroredTask) -> str:
    if row.prompt is None:
        return row.body or ""
    try:
        app = None if project_path(ref) is not None else github_app.shared_app(settings)
        return await read_prompt(ref, app, row.prompt)
    except (HomeError, GitHubAppConfigError) as exc:
        raise TaskReadError(str(exc)) from exc


async def find_internal(
    settings: Settings, session: AsyncSession, registered: list[ProjectRef], task_key: str, project: str | None
) -> FoundTask:
    """
    Find internal task `task_key` by its mirror row, in the project its key names; 404 when it has none.

    A closed one is found closed (`TaskCheck.closed`). Its subject must be a registered project (404 otherwise), whose
    config gives the run's repositories.
    """
    owner = (parse_key(task_key).project or "").lower()
    ref = next((r for r in registered if r.name.lower() == owner), None)
    row = await find(session, task_key)
    if ref is None or (project is not None and project.lower() != owner) or row is None or row.minimal:
        raise StartError(404, f"Task {task_key} not found in {f'project {project}' if project else 'any project'}")
    config, workflows = await project_files(settings, ref)
    task = task_of(row).model_copy(update={"body": await _internal_body(settings, ref, row)})
    edit = is_edit_task(row.key) or is_analyze_task(row.key)  # works for its subject, on its home alone
    chat = gate_of_chat(row.key)  # a gate's chat works for its subject too, on the gated run's branch
    subject = await _subject(settings, session, registered, row.subject, home_only=edit)
    branch, factory_pool = await gated_run(session, chat[0]) if chat is not None else (None, False)
    setup = edit and await _is_onboarding(session, row.subject)  # a factory run, on its pool and at its cost
    if subject is not None and is_edit_task(row.key) and not setup:
        factory_pool = bool((await read_member(settings, subject.ref)).config_error)
    return FoundTask(
        ref,
        config,
        TaskCheck(task=task, missing_deps=[], closed=row.state == "closed"),
        workflows,
        workflow=row.workflow,
        due_since=row.due_since,
        scheduled=row.cron is not None,
        subject=subject,
        works_for=subject.ref if (edit or chat) and not setup and subject is not None else None,
        onboarding_choices=row.onboarding_choices,
        branch=branch,
        factory_pool=factory_pool,
    )


async def _is_onboarding(session: AsyncSession, name: str | None) -> bool:
    status = await session.scalar(select(Project.status).where(func.lower(Project.name) == (name or "").lower()))
    return status == ProjectStatus.ONBOARDING


async def gated_run(session: AsyncSession, run_id: str) -> tuple[str, bool]:
    """
    Return the branch the gated run `run_id` works on, and whether it runs on the factory's pool.

    Its branch is its task's, or a scheduled task's own for that run. It runs on the factory's pool when it is a factory
    run working for no project (onboarding), or one that started there (`Run.factory_pool`). 404 when it is unknown.
    """
    run = await session.get(Run, run_id)
    if run is None:
        raise StartError(404, f"The gate's run {run_id} is unknown")
    row = await find(session, run.task_key)
    scheduled = row is not None and row.cron is not None
    project = await session.get(Project, run.project_id)
    onboarding = run.for_project_id is None and project is not None and is_factory(project.name)
    factory_pool = run.factory_pool or onboarding
    return branch_name(run.task_key, run_number(run.workflow_id) if scheduled else None), factory_pool


async def _subject(
    settings: Settings,
    session: AsyncSession,
    registered: list[ProjectRef],
    name: str | None,
    *,
    home_only: bool = False,
) -> Subject | None:
    """
    Return the subject with its repositories: an onboarding one's registered rows, else its config's.

    `home_only` (AI edit): its home alone, never read from its `.fact/`, which may be refused (`_home`).
    """
    if name is None:
        return None
    ref = next((r for r in registered if r.name.lower() == name.lower()), None)
    if ref is None:
        raise StartError(404, f"The task's subject, project {name}, is not registered")
    project = await session.scalar(select(Project).where(Project.name == ref.name))
    if home_only:
        return Subject(ref, [await _home(settings, session, ref, project)])
    if project is not None and project.status == ProjectStatus.ONBOARDING:
        rows = await session.scalars(select(Repository).where(Repository.project_id == project.id))
        return Subject(ref, [_repository(r) for r in rows])
    config, _ = await project_files(settings, ref)
    return Subject(ref, config.repositories)


async def _home(
    settings: Settings, session: AsyncSession, ref: ProjectRef, project: Project | None
) -> RepositoryConfig:
    """
    Return the subject's home repository: its registered row, else as its config lists it, else on `main`.

    A config that cannot be read (a refused `.fact/`) is no error: the home's default branch is then `main`.
    """
    if project is not None:
        query = select(Repository).where(
            Repository.project_id == project.id, func.lower(Repository.full_name) == ref.home.lower()
        )
        if (row := await session.scalar(query)) is not None:
            return _repository(row).model_copy(update={"merge_order": 0})
    try:
        config, _ = await project_files(settings, ref)
    except (ConfigError, TaskReadError) as exc:
        log.info("edit_home_unread", project=ref.name, error=str(exc))
    else:
        if (
            listed := next((r for r in config.repositories if r.full_name.lower() == ref.home.lower()), None)
        ) is not None:
            return listed
    return RepositoryConfig(full_name=ref.home, role=HOME_ROLE, default_branch=DEFAULT_BRANCH)


def _repository(row: Repository) -> RepositoryConfig:
    return RepositoryConfig(
        full_name=row.full_name, role=row.role or "", default_branch=row.default_branch, merge_order=row.merge_order
    )
