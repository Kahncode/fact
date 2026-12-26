"""
Start a run: find the task's project, read the task from its default branch, and build the workflow input.

An internal task (`fact:<project>/<name>`) is read from its mirror row instead (`find_internal`). A scheduled task runs
the workflow its file names, never routed, with its body, or its prompt file's text, as the body, on a
fresh branch per run and with no handoff note. A task fact created (`fact.api.internal_tasks`) runs as an issue does:
its project's `route` hook routes it, its runs share its branch and get the handoff note. A task is found in its
project's task source by `fact.api.run_start_search`. A workspace holds only the repositories the API admitted
(`admitted_workspace`, `fact.api.repository_confirmations.admitted`), never one a refused version adds on the default branch.

A task of a built-in workflow (AI edit's `fact:<project>/edit-<n>`, an analysis's, a gate's chat's) runs it on
`builtin-<project>`, as a run of its project (`FoundTask.built_in`, `runs.built_in`): on its pool, at its cost. AI edit's
and an analysis's workspace is the project's home alone, from its registered row (`FoundTask.repositories`); a gate's
chat's holds all its repositories on the chat's own work branch, and reads the gated run's (`FoundTask.gated`,
`fact.api.run_start_internal`).
"""

import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

from fact.api.planning_sessions import proposal_settled
from fact.api.repository_confirmations import admitted
from fact.api.task_ref import TaskCheck
from fact.core.artifacts import ArtifactStore, handoff_key
from fact.core.benchmarks import Forced
from fact.core.enums import RunStatus, StartedBy
from fact.core.experiments import RunExperiments, assign
from fact.core.models import Project, Run
from fact.core.pools import RunnerPoolSettings
from fact.core.project_config import ProjectConfig, RepositoryConfig
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.tasks import branch_name, planning_branch, safe_key
from fact.core.types import RepoCheckout, RunInput, SavedSession
from fact.core.workflow_config import WorkflowConfig, workflow_stages
from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


class StartError(Exception):
    """A run cannot start; `status` is the HTTP status to answer with."""

    def __init__(self, status: int, detail: str | dict[str, object]) -> None:
        super().__init__(str(detail))
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class GatedRun:
    """The run a gate's chat is about, as its start needs it: its task, and the branch it works on."""

    task_key: str
    branch: str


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
    # the repositories its workspace holds when not its project's config's: AI edit's and an analysis's home alone; None:
    # its config's
    repositories: list[RepositoryConfig] | None = None
    built_in: bool = False  # it runs one of fact's built-in workflows (`fact.core.builtin_workflows`)
    forced: Forced | None = (
        None  # the variant its start forces: a comparison, Run on a task, a restart (`fact.api.forced_starts`)
    )
    benchmark: bool = False  # a benchmark run's start: the default of every experiment but the one `forced` names
    gated: GatedRun | None = (
        None  # a gate's chat: the run at the gate, which its plan is about and whose branch it reads
    )
    # a planning session on it (the project's planning workflow): it works on a branch of its own (`planning_branch`)
    planning: bool = False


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
    would describe an older state of the branch. `fact.api.sync.run_files` keeps that note past its run's other files:
    change its rule with this one.
    """
    query = (
        select(Run.id)
        .where(Run.project_id == project_id, Run.task_key == task_key, Run.status == RunStatus.FINISHED)
        .where(Run.started_at.is_not(None))
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    run_id = await session.scalar(query)
    if run_id is None or await proposal_settled(session, run_id):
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


async def admitted_workspace(session: AsyncSession, found: FoundTask) -> FoundTask:
    """Keep in the run's workspace only the repositories the API admitted."""
    repositories = await admitted(session, found.ref, found.config.repositories)
    config = found.config.model_copy(update={"repositories": repositories})
    own = found.repositories
    if own is not None:
        own = await admitted(session, found.ref, own)
    return replace(found, config=config, repositories=own)


def run_experiments(found: FoundTask, run_id: str) -> RunExperiments:
    """
    Assign the run a variant or the default of each experiment its project declares; keep only the variants.

    A forced variant (`FoundTask.forced`) overrides its experiment's hash; one the config no longer declares is 409. A
    benchmark run gets the default of every other experiment. A built-in run is in no experiment: `{}`.
    """
    if found.built_in:
        return {}
    forced = (found.forced.experiment, found.forced.variant) if found.forced else None
    try:
        return assign(found.config.experiments, run_id, forced, by_probability=not found.benchmark)
    except ValueError as exc:
        raise StartError(409, str(exc)) from exc


def run_input(  # noqa: PLR0913 - the task and the run's own facts
    found: FoundTask,
    run_id: str,
    pool: RunnerPoolSettings,
    run_url: str = "",
    handoff_ref: str | None = None,
    *,
    started_by: StartedBy = StartedBy.PERSON,
    number: int | None = None,
    idle_stop: timedelta | None = None,
    proposal: dict[str, Any] | None = None,
    resumed_session: SavedSession | None = None,
    task_branch: str | None = None,
) -> RunInput:
    """
    Build the workflow input; `number` is the run's `n` (`run-<key>-<n>`), which a scheduled task's branch takes.

    A planning session works on its own branch (`planning_branch`), and `task_branch` is the branch an earlier run of
    the task worked on, which it reads (`fact.api.task_branches`). So does a gate's chat, which reads the gated run's
    branch and plans for its task (`FoundTask.gated`).

    The repositories are `FoundTask.repositories` when set, else its project's, and the one holding `.fact/` its
    project's home. `pool` (keyed) is the one it starts on (`fact.api.start_pools`), with its runner workflow and job
    deadline margin when it is a `github` one.
    """
    task = found.check.task
    if found.planning or found.gated is not None:
        branch = planning_branch(task.key)
    else:
        branch = branch_name(task.key, number if found.scheduled else None)
    workspace = found.repositories if found.repositories is not None else found.config.repositories
    repos = [
        RepoCheckout(full_name=r.full_name, default_branch=r.default_branch, branch=branch, role=r.role)
        for r in sorted(workspace, key=lambda r: r.merge_order)
    ]
    holding = found.ref.home.lower()
    given: dict[str, Any] = {} if idle_stop is None else {"idle_stop": idle_stop}
    return RunInput(
        run_id=run_id,
        project=found.ref.name,
        built_in=found.built_in,
        task=task,
        repos=repos,
        complexity=task.complexity,
        home_repo=next((r.full_name for r in repos if r.full_name.lower() == holding), None),
        stages=workflow_stages(found.workflows, workflow_type(found)),
        step_defaults=found.config.step_defaults,
        run_url=run_url,
        handoff_ref=handoff_ref,
        task_branch=found.gated.branch if found.gated is not None else task_branch,
        plan_task=found.gated.task_key if found.gated is not None else None,
        experiments=run_experiments(found, run_id),
        declared_experiments=[] if found.built_in else sorted(found.config.experiments),
        started_by=started_by,
        runner_pool=pool.name,
        runner_workflow=pool.runner_workflow,
        job_deadline_margin=pool.job_deadline_margin,
        planning_paths=found.config.planning.direct_paths,
        classify=found.config.classify,
        reviewers=found.config.reviewers,
        proposal=proposal,
        resumed_session=resumed_session,
        **given,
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
