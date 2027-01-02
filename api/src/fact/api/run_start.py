"""
Start a run: find the task's project, read the task from its default branch, and build the workflow input.

An internal task (`fact:<project>/<name>`) is read from its mirror row instead (`find_internal`). A scheduled task runs
the workflow its file names, never routed, with its body, or its prompt file's text, as the body, on a
fresh branch per run and with no handoff note. A task fact created (`fact.api.internal_tasks`) runs as an issue does:
its project's `route` hook routes it, its runs share its branch and get the handoff note. A task is found in its
project's task source by `fact.api.run_start_search`. A workspace holds only the repositories the API admitted
(`admitted_workspace`, `fact.api.repository_confirmations.admitted`), never one a refused version adds on the default branch.

A task of a built-in workflow (an analysis's `fact:<project>/analyze-<experiment>`) runs it on `builtin-<project>`, as a
run of its project (`FoundTask.built_in`, `runs.built_in`): on its pool, at its cost. Its workspace is the project's home
alone, from its registered row (`FoundTask.repositories`).

A gate's chat runs the project's own `chat` workflow, as any chat: its workspace holds all the project's repositories on
the chat's own work branch, and reads the gated run's (`FoundTask.gated`, `fact.api.run_start_internal`).
"""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

from fact.api.repository_confirmations import admitted
from fact.api.task_ref import TaskCheck
from fact.core.benchmarks import Forced
from fact.core.enums import OPEN_RUN_STATUSES, RunStatus, RunTrigger, StartedBy
from fact.core.experiments import RunExperiments, assign
from fact.core.models import Project, Run
from fact.core.pools import RunnerPoolSettings
from fact.core.project_config import ProjectConfig, RepositoryConfig
from fact.core.saved_sessions import SavedSession
from fact.core.settings import Settings
from fact.core.settings_sections import ProjectRef
from fact.core.tasks import branch_name, planning_branch, safe_key
from fact.core.types import RepoCheckout, RunInput
from fact.core.workflow_config import WorkflowConfig, workflow_stages
from sqlalchemy import select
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
    # the workflow it runs: named by its schedule file (or planning), else the one `route` chose for this start;
    # None: not routed yet
    workflow: str | None = None
    due_since: datetime | None = None  # a scheduled task's fire no run consumed yet
    scheduled: bool = False  # a scheduled task: a fresh branch per run, no handoff note, started only while due
    # the repositories its workspace holds when not its project's config's: an analysis's home alone; None:
    # its config's
    repositories: list[RepositoryConfig] | None = None
    built_in: bool = False  # it runs one of fact's built-in workflows (`fact.core.builtin_workflows`)
    forced: Forced | None = (
        None  # the variant its start forces: a comparison, Run on a task, a restart (`fact.api.forced_starts`)
    )
    # the key of the one pool the run keeps to for its whole life (a comparison's setup, Run on a task); None: by priority
    kept_pool: str | None = None
    benchmark: bool = False  # a benchmark run's start: the default of every experiment but the one `forced` names
    gated: GatedRun | None = (
        None  # a gate's chat: the run at the gate, which its plan is about and whose branch it reads
    )
    # a planning session on it (the project's chat workflow): it works on a branch of its own (`planning_branch`)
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


async def latest_handoff(session: AsyncSession, project_id: int, task_key: str) -> str | None:
    """
    Id of the task's latest finished work run, whatever its outcome, when it left a handoff note to read; else None.

    Never a chat's: a planning run works on a branch of its own, and the next work run reads the chat in the task's
    conversation. A scheduled task's run gets none (its caller does not ask): each of its runs is new work, on a fresh
    branch.

    Runs that never started (a failed start) are skipped. Every end the workflow records writes a note
    (`fact.sdk.lifecycle`), so the latest run's note describes the branch as the next run finds it. That run gives
    none when it left no note: written before every end wrote one, writing it failed, or no workflow code ran at its
    end (a forced stop, or a run recorded from Temporal, `fact.api.stopped_run` and `fact.api.foreman.closed_runs`). An
    older run's note is never used: it would describe an older state of the branch.
    """
    query = (
        select(Run.id, Run.handoff_note.is_not(None))
        .where(Run.project_id == project_id, Run.task_key == task_key, Run.status == RunStatus.FINISHED)
        .where(Run.started_at.is_not(None), Run.trigger != RunTrigger.PLAN)
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    run_id, noted = (await session.execute(query)).first() or (None, False)
    return run_id if noted else None


async def active_run_id(session: AsyncSession, project: str, task_key: str, *, planning: bool = False) -> str | None:
    """
    Id of the task's active work run (queued, running or waiting), if any; with `planning`, of its chat's run instead.

    A task has at most one active run of each sort, and neither holds back the other.
    """
    of_sort = Run.trigger == RunTrigger.PLAN if planning else Run.trigger != RunTrigger.PLAN
    query = (
        select(Run.id)
        .join(Project, Project.id == Run.project_id)
        .where(Project.name == project, Run.task_key == task_key, Run.status.in_(OPEN_RUN_STATUSES), of_sort)
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(1)
    )
    return await session.scalar(query)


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
    handoff_run_id: str | None = None,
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
    branch = planning_branch(task.key) if found.planning else branch_name(task.key, number if found.scheduled else None)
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
        handoff_run_id=handoff_run_id,
        task_branch=found.gated.branch if found.gated is not None else task_branch,
        task_closed=found.check.closed,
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

    The one it names (a scheduled task, planning), else the one its project's `route` hook chose for this
    start (`fact.api.routing`, set by `start_task` before the run is built).
    """
    if found.workflow is None:
        msg = f"{found.check.task.key} names no workflow and was not routed"
        raise ValueError(msg)
    return found.workflow
