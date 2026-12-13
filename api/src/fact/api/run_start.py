"""
Start a run: find the task's project, read the task from its default branch, and build the workflow input.

An internal task (`fact:<project>/<name>`) is read from its mirror row instead (`find_internal`). A scheduled task runs
the workflow its file names, never routed, with its body, or its prompt file's text, as the body, on a
fresh branch per run and with no handoff note. A task fact created (`fact.api.internal_tasks`) runs as an issue does:
its project's `route` hook routes it, its runs share its branch and get the handoff note; with a subject, its workspace is the subject
project's repositories: an onboarding subject's are its registered rows (its home), as nothing of its `.fact/` is read,
and its New project choices, stored on the task, go to every run of it (`RunInput.onboarding_choices`, Restart's too).
A workspace holds only the repositories the API admitted (`admitted_workspace`, `fact.api.repository_admins.admitted`),
never one a refused version adds on the default branch.

An AI edit's session task (`fact:_factory/edit-<n>`, `is_edit_task`) works for its subject (`FoundTask.works_for`): its
workspace is the subject's home alone, from its registered row, nothing of its `.fact/` read (it may be refused), and
its run goes on the subject's runner pool, as the pool it last named (`fact.api.pools.read_member`), its cost the
subject's (`Run.for_project_id`).
"""

import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

from fact.api.planning_sessions import proposal_discarded
from fact.api.repository_confirmations import admitted
from fact.api.task_ref import TaskCheck, TaskReadError, check_task, project_tasks
from fact.core.artifacts import ArtifactStore, handoff_key
from fact.core.benchmarks import Forced
from fact.core.config_files import ConfigError
from fact.core.enums import RunStatus, StartedBy
from fact.core.experiments import RunExperiments, assign
from fact.core.logging import get_logger
from fact.core.models import Project, Run
from fact.core.project_config import ProjectConfig, RepositoryConfig, project_pool
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.tasks import branch_name, safe_key
from fact.core.types import RepoCheckout, RunInput, SavedSession
from fact.core.workflow_config import WorkflowConfig, workflow_stages
from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


class StartError(Exception):
    """A run cannot start; `status` is the HTTP status to answer with."""

    def __init__(self, status: int, detail: str | dict[str, object]) -> None:
        super().__init__(str(detail))
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class Subject:
    """The project an internal task works on when not its own: its repositories make the run's workspace."""

    ref: ProjectRef
    repositories: list[RepositoryConfig]


@dataclass(frozen=True)
class FoundTask:
    ref: ProjectRef
    config: ProjectConfig
    check: TaskCheck
    workflows: dict[str, WorkflowConfig] = field(default_factory=dict)  # the project's workflow files, by name
    # the workflow it runs: named by its schedule file (or planning, AI edit), else the one `route` chose for this start;
    # None: not routed yet
    workflow: str | None = None
    due_since: datetime | None = None  # a scheduled task's fire no run consumed yet
    scheduled: bool = False  # a scheduled task: a fresh branch per run, no handoff note, started only while due
    subject: Subject | None = None  # an internal task's subject project, when not its own
    works_for: ProjectRef | None = None  # an AI edit's subject: its pool runs it and its Insights count it
    onboarding_choices: dict[str, Any] | None = None  # an onboarding task's New project choices, as stored
    forced: Forced | None = None  # a benchmark run's variant forced by Compare (`fact.api.benchmark_starts`)


def workflow_id(task_key: str, n: int) -> str:
    return f"run-{safe_key(task_key)}-{n}"


def run_number(wf_id: str) -> int:
    """Return the `n` of `run-<key>-<n>`."""
    return int(wf_id.rsplit("-", 1)[1])


async def next_run_number(session: AsyncSession, task_key: str) -> int:
    """Next `n` for `run-<key>-<n>`: one past the highest used for this task, so numbers are never reused."""
    prefix = f"run-{safe_key(task_key)}-"
    ids = await session.scalars(select(Run.workflow_id).where(Run.workflow_id.startswith(prefix, autoescape=True)))
    used = [int(rest) for wid in ids if (rest := wid.removeprefix(prefix)).isdigit()]
    return max(used, default=0) + 1


async def latest_handoff(session: AsyncSession, store: ArtifactStore, project_id: int, task_key: str) -> str | None:
    """
    Key of the handoff note the task's latest finished run left, whatever its outcome; else None.

    A scheduled task's run gets none (its caller does not ask): each of its runs is new work, on a fresh branch.

    Runs that never started (a failed start) are skipped. Every end the workflow records writes a note
    (`fact.sdk.lifecycle`), so the latest run's note describes the branch as the next run finds it. That run gives
    none when it is a planning run whose draft was discarded (Plan starts afresh), or when it left no note: written
    before every end wrote one, writing it failed, or no workflow code ran at its end (a forced stop, or a run recorded
    from Temporal, `fact.api.stopped_run` and `fact.api.sync.closed_runs`). An older run's note is never used: it
    would describe an older state of the branch.
    """
    query = (
        select(Run.id)
        .where(Run.project_id == project_id, Run.task_key == task_key, Run.status == RunStatus.FINISHED)
        .where(Run.started_at.is_not(None))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    run_id = await session.scalar(query)
    if run_id is None or await proposal_discarded(session, run_id):
        return None
    return key if await asyncio.to_thread(store.exists, key := handoff_key(run_id)) else None


ACTIVE_STATUSES = (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING)


async def active_run_id(session: AsyncSession, project: str, task_key: str) -> str | None:
    """Id of the task's active run (queued, running or waiting), if any: a task has at most one at a time."""
    query = (
        select(Run.id)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.task_key == task_key, Run.status.in_(ACTIVE_STATUSES))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    return await session.scalar(query)


def counts_as_run() -> ColumnElement[bool]:
    """Match the runs that count: all but a start that never reached Temporal (see `_mark_start_failed`)."""
    return or_(Run.status != RunStatus.FINISHED, Run.started_at.is_not(None), Run.ended_at.is_not(None))


def temporal_link(settings: Settings, namespace: str, wf_id: str) -> str:
    """Return the workflow's page in Temporal's Web UI, in its project's `namespace`; "" without `temporal.ui_url`."""
    if not settings.temporal.ui_url:
        return ""
    ns = quote(namespace, safe="")
    return f"{settings.temporal.ui_url.rstrip('/')}/namespaces/{ns}/workflows/{quote(wf_id, safe='')}"


async def _lookup(settings: Settings, ref: ProjectRef, task_key: str, *, trust: bool) -> FoundTask | None:
    async with project_tasks(settings, ref) as tasks:
        if tasks is None:
            return None
        check = await check_task(tasks.source, task_key, trust=trust)
        return FoundTask(ref, tasks.config, check, tasks.workflows) if check else None


def _candidates(registered: list[ProjectRef], project: str | None) -> list[ProjectRef]:
    if project is None:
        return list(registered)
    refs = [r for r in registered if r.name == project]
    if not refs:
        raise StartError(404, f"Unknown project: {project}")
    return refs


async def _search(
    settings: Settings, refs: list[ProjectRef], task_key: str, *, strict: bool, trust: bool
) -> tuple[list[FoundTask], list[str]]:
    """Look in each project's task source; unless `strict`, a broken project is skipped, not fatal."""
    found: list[FoundTask] = []
    skipped: list[str] = []
    for ref in refs:
        try:
            f = await _lookup(settings, ref, task_key, trust=trust)
        except (ConfigError, TaskReadError) as exc:
            if strict:
                raise
            log.warning("task_search_skipped_project", project=ref.name, error=str(exc))
            skipped.append(f"{ref.name}: {exc}")
            continue
        if f is not None:
            found.append(f)
    return found, skipped


async def find_task(
    settings: Settings, registered: list[ProjectRef], task_key: str, project: str | None, *, trust: bool = True
) -> FoundTask:
    """
    Find the registered project whose task source holds `task_key`: the given one, else every one.

    With `trust` (every start but a planning session's), the check reads whether the task's text is trusted.
    """
    refs = _candidates(registered, project)
    found, skipped = await _search(settings, refs, task_key, strict=project is not None, trust=trust)
    if not found:
        where = f"project {project}" if project else "any project"
        detail = f"Task {task_key} not found in the task source of {where}"
        if skipped:
            detail += " (skipped: " + "; ".join(skipped) + ")"
        raise StartError(404, detail)
    if len(found) > 1:
        names = ", ".join(f.ref.name for f in found)
        raise StartError(409, f"Task {task_key} is in several projects ({names}): pass project")
    return found[0]


async def admitted_workspace(session: AsyncSession, found: FoundTask) -> FoundTask:
    """Keep in the run's workspace only the repositories the API admitted, its project's and its subject's."""
    repositories = await admitted(session, found.ref, found.config.repositories)
    config = found.config.model_copy(update={"repositories": repositories})
    subject = found.subject
    if subject is not None:
        subject = Subject(subject.ref, await admitted(session, subject.ref, subject.repositories))
    return replace(found, config=config, subject=subject)


def run_experiments(found: FoundTask, run_id: str) -> RunExperiments:
    """
    Assign the run a variant or the default of each experiment its project declares; keep only the variants.

    A forced variant (`FoundTask.forced`) overrides its experiment's hash; one the config no longer declares is 409.
    """
    forced = (found.forced.experiment, found.forced.variant) if found.forced else None
    try:
        return assign(found.config.experiments, run_id, forced)
    except ValueError as exc:
        raise StartError(409, str(exc)) from exc


def run_input(  # noqa: PLR0913 - the task and the run's own facts
    found: FoundTask,
    run_id: str,
    run_url: str = "",
    handoff_ref: str | None = None,
    started_by: StartedBy = StartedBy.PERSON,
    *,
    number: int | None = None,
    idle_stop: timedelta | None = None,
    runner_workflow: str | None = None,
    job_deadline_margin: timedelta | None = None,
    proposal: dict[str, Any] | None = None,
    resumed_session: SavedSession | None = None,
    runner_pool: str | None = None,
) -> RunInput:
    """
    Build the workflow input; `number` is the run's `n` (`run-<key>-<n>`), which a scheduled task's branch takes.

    `runner_pool`: the key of the pool it runs on when not its project's (an AI edit's, its subject's).

    The repositories are the task's subject's when it has one, else its project's. `runner_workflow`: the runner
    workflow of the project's pool when it is a `github` one (`RunnerPoolSettings.runner_workflow`), and
    `job_deadline_margin` that pool's own.
    """
    task = found.check.task
    branch = branch_name(task.key, number if found.scheduled else None)
    workspace = found.subject or Subject(found.ref, found.config.repositories)
    repos = [
        RepoCheckout(full_name=r.full_name, default_branch=r.default_branch, branch=branch, role=r.role)
        for r in sorted(workspace.repositories, key=lambda r: r.merge_order)
    ]
    home = next((r.full_name for r in repos if r.full_name.lower() == workspace.ref.home.lower()), None)
    return RunInput(
        run_id=run_id,
        project=found.ref.name,
        subject=found.subject.ref.name if found.subject else None,
        task=task,
        repos=repos,
        complexity=task.complexity,
        home_repo=home,
        stages=workflow_stages(found.workflows, workflow_type(found)),
        step_defaults=found.config.step_defaults,
        run_url=run_url,
        handoff_ref=handoff_ref,
        experiments=run_experiments(found, run_id),
        started_by=started_by,
        runner_pool=runner_pool or project_pool(found.ref.name, found.config).name,
        runner_workflow=runner_workflow,
        planning_paths=found.config.planning.direct_paths,
        classify=found.config.classify,
        proposal=proposal,
        resumed_session=resumed_session,
        onboarding_choices=found.onboarding_choices,
        **({} if idle_stop is None else {"idle_stop": idle_stop}),
        **({} if job_deadline_margin is None else {"job_deadline_margin": job_deadline_margin}),
    )


def workflow_type(found: FoundTask) -> str:
    """
    Return the workflow the task runs.

    The one it names (a scheduled task, planning, AI edit), else the one its project's `route` hook chose for this
    start (`fact.api.routing`, set by `start_task` before the run is built).
    """
    if found.workflow is None:
        msg = f"{found.check.task.key} names no workflow and was not routed"
        raise ValueError(msg)
    return found.workflow
