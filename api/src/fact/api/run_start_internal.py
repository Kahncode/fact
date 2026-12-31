"""
Find an internal task to start (`fact.api.run_start`): its mirror row, its body, and its workspace's repositories.

A task of a built-in workflow (`fact.core.builtin_workflows`: an analysis, a gate's chat, a chat on results) runs it as a run of
its own project (`FoundTask.built_in`): its workflow files are fact's (`builtin/.fact/workflows/`), never the project's,
which are not even read. Of its `.fact/`, only `project.yaml` is.
A results chat's and an analysis's workspace is the project's home alone, from its registered row, so a `.fact/` it changes is
never read for it. A gate's chat holds all the project's repositories, on a work branch of its own, and reads the gated
run's branch (`gated_run`).
"""

from dataclasses import replace

from fact.api.mirror.store import find
from fact.api.mirror_writes.internal import task_of
from fact.api.project_home import HomeError, project_settings
from fact.api.project_schedules import read_prompt
from fact.api.run_start import FoundTask, GatedRun, StartError, run_number
from fact.api.task_ref import TaskCheck, TaskReadError, project_files
from fact.core.builtin_workflows import builtin_root, is_builtin_workflow
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.models import Project, Repository, Run
from fact.core.project_config import ProjectConfig, RepositoryConfig
from fact.core.settings import Settings, project_path
from fact.core.settings_sections import ProjectRef
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import branch_name, gate_of_chat, is_analyze_task, opens_own_pr, parse_key
from fact.core.workflow_config import WorkflowConfig, load_workflow_configs
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

HOME_ROLE = "home"  # a built-in run's one repository, its project's home, when its config does not say its role
DEFAULT_BRANCH = "main"  # its default branch when neither its registered row nor its config says


async def _internal_body(settings: Settings, ref: ProjectRef, row: MirroredTask) -> str:
    if row.prompt is None:
        return row.body or ""
    try:
        app = None if project_path(ref) is not None else github_app.shared_app(settings)
        return await read_prompt(ref, app, row.prompt)
    except (HomeError, GitHubAppConfigError) as exc:
        raise TaskReadError(str(exc)) from exc


async def _builtin_files(settings: Settings, ref: ProjectRef) -> tuple[ProjectConfig, dict[str, WorkflowConfig]]:
    """Read what a built-in workflow's run takes: the project's `project.yaml`, and fact's own workflow files."""
    try:
        return await project_settings(settings, ref), load_workflow_configs(builtin_root())
    except HomeError as exc:
        raise TaskReadError(str(exc)) from exc


async def find_internal(  # noqa: PLR0913 - where to look, for what, and how it starts
    settings: Settings,
    session: AsyncSession,
    registered: list[ProjectRef],
    task_key: str,
    project: str | None,
    *,
    plan: bool = False,
) -> FoundTask:
    """
    Find internal task `task_key` by its mirror row, in the project its key names; 404 when it has none.

    A closed one is found closed (`TaskCheck.closed`). `plan`: a chat's start, which an invalid workflow file never stops.
    """
    owner = (parse_key(task_key).project or "").lower()
    ref = next((r for r in registered if r.name.lower() == owner), None)
    row = await find(session, task_key)
    if ref is None or (project is not None and project.lower() != owner) or row is None or row.minimal:
        raise StartError(404, f"Task {task_key} not found in {f'project {project}' if project else 'any project'}")
    # a scheduled task names a workflow of its project's own `.fact/`, even one called as a built-in is
    built_in = row.cron is None and is_builtin_workflow(row.workflow)
    if built_in:
        config, workflows = await _builtin_files(settings, ref)
    else:
        config, workflows = await project_files(settings, ref, skip_invalid=plan)
    task = task_of(row).model_copy(update={"body": await _internal_body(settings, ref, row)})
    found = FoundTask(
        ref,
        config,
        TaskCheck(task=task, missing_deps=[], closed=row.state == "closed"),
        workflows,
        workflow=row.workflow,
        due_since=row.due_since,
        scheduled=row.cron is not None,
        built_in=built_in,
    )
    if built_in and (chat := gate_of_chat(row.key)) is not None:
        return replace(found, gated=await gated_run(session, chat[0]))
    if built_in and (opens_own_pr(row.key) or is_analyze_task(row.key)):  # its home alone, from its registered row
        return replace(found, repositories=[await _home(session, ref, config)])
    return found


async def gated_run(session: AsyncSession, run_id: str) -> GatedRun:
    """
    Return the gated run `run_id`: its task, and the branch it works on (its task's, or a scheduled task's for that run).

    404 when it is unknown.
    """
    run = await session.get(Run, run_id)
    if run is None:
        raise StartError(404, f"The gate's run {run_id} is unknown")
    row = await find(session, run.task_key)
    scheduled = row is not None and row.cron is not None
    return GatedRun(run.task_key, branch_name(run.task_key, run_number(run.workflow_id) if scheduled else None))


async def _home(session: AsyncSession, ref: ProjectRef, config: ProjectConfig) -> RepositoryConfig:
    """Return the project's home repository: its registered row, else as its config lists it, else on `main`."""
    query = (
        select(Repository)
        .join(Project, Project.id == Repository.project_id)
        .where(Project.name == ref.name, func.lower(Repository.full_name) == ref.home.lower())
    )
    if (row := await session.scalar(query)) is not None:
        return _repository(row).model_copy(update={"merge_order": 0})
    listed = next((r for r in config.repositories if r.full_name.lower() == ref.home.lower()), None)
    return listed or RepositoryConfig(full_name=ref.home, role=HOME_ROLE, default_branch=DEFAULT_BRANCH)


def _repository(row: Repository) -> RepositoryConfig:
    return RepositoryConfig(
        full_name=row.full_name, role=row.role or "", default_branch=row.default_branch, merge_order=row.merge_order
    )
