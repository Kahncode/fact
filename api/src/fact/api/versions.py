"""
The factory's versions, for `GET /versions` and `fact versions`: the worker generations, their workers and open runs.

A generation (`fact.core.generations`) is a factory pin with each project's home SHA; the newest is current. For each
one this reads whether its worker process runs (its record `worker-<id>` in `<data_dir>/run/`, the pid alive with the
same start time), each project version's state in Temporal (the `wf-<project>` worker deployment, or
`builtin-<project>` for fact's built-in workflows served for it: current, ramping, `DRAINING`, `DRAINED`) and the runs still open on it (queued, running or waiting, by `Run.worker_version`). It also
lists the pins on disk no generation names and the SHA in `pinned/current`
(`docs/spec/upgrades.md`, Upgrading while it runs).
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from enum import StrEnum

from fact.api.temporal import TemporalConnection
from fact.core import generations, pins, process_records
from fact.core.activity_contract import workflow_queue
from fact.core.builtin_workflows import builtin_queue
from fact.core.enums import RunStatus
from fact.core.generations import Generation, version_id, worker_names
from fact.core.models import Project, Run
from fact.core.process_records import ProcessRecord
from fact.core.settings import Settings
from fact.core.temporal_namespaces import deployment_namespace
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.api.deployment.v1 import WorkerDeploymentVersion
from temporalio.api.enums.v1 import VersionDrainageStatus, WorkerDeploymentVersionStatus
from temporalio.api.workflowservice.v1 import (
    DescribeWorkerDeploymentVersionRequest,
    DescribeWorkerDeploymentVersionResponse,
)
from temporalio.client import Client
from temporalio.service import RPCError, RPCStatusCode

TEMPORAL_TIMEOUT_S = 10.0  # every version together; the server is local
OPEN = (RunStatus.QUEUED, RunStatus.RUNNING, RunStatus.WAITING)
Version = tuple[str, str]  # (deployment name, build id)


class VersionState(StrEnum):
    """A worker deployment version as Temporal reports it."""

    CURRENT = "current"  # new runs start on it
    RAMPING = "ramping"
    DRAINING = "draining"  # not current, runs still pinned to it
    DRAINED = "drained"  # not current, no run pinned to it
    INACTIVE = "inactive"  # never current, or Temporal has not checked its drainage yet
    NOT_FOUND = "not_found"  # never polled: Temporal does not know it


DrainageLookup = Callable[[Sequence[Version]], Awaitable[dict[Version, VersionState]]]


class ProjectVersionOut(BaseModel):
    project: str
    home_sha: str  # the factory SHA for a `built_in` one
    version_id: str  # `<factory SHA[:12]>+<config version>`, the build id of its deployment; "": unknown
    built_in: bool = False  # fact's built-in workflows served for the project (`builtin-<project>`), not its own
    state: VersionState | None  # None: Temporal could not be asked (`VersionsOut.temporal_error`)
    open_runs: int


class WorkerProcessOut(BaseModel):
    """One of a generation's worker processes: its control worker or its runner (`worker` for a pin before the split)."""

    name: str  # its record in `<data_dir>/run/`: `worker-<id>-control`, `worker-<id>-runner`
    role: str  # `control`, `runner`, or `worker`
    running: bool
    pid: int | None


class GenerationOut(BaseModel):
    id: str
    factory_sha: str
    current: bool  # the newest generation: its versions are the ones new runs start on
    starting: bool  # its control worker has not got through its start yet
    worker_running: bool  # one of its worker processes runs
    worker_pid: int | None  # its control worker's (or a pin's before the split, its one worker's)
    open_runs: int
    projects: list[ProjectVersionOut]
    workers: list[WorkerProcessOut] = []  # its worker processes: the control worker, then the runner


class PinOut(BaseModel):
    path: str  # `pinned/factory/<sha>` or `pinned/projects/<project>/<sha>`
    sha: str
    project: str | None  # None: a factory pin


class VersionsOut(BaseModel):
    current_pin: str | None  # the SHA in `pinned/current`; None when nothing is pinned
    generations: list[GenerationOut]  # newest first
    unused_pins: list[PinOut]  # pins on disk that belong to no generation
    temporal_error: str | None = None  # why Temporal could not be asked, when it could not


def state_of(response: DescribeWorkerDeploymentVersionResponse) -> VersionState:
    info = response.worker_deployment_version_info
    if info.status == WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_CURRENT:
        return VersionState.CURRENT
    if info.status == WorkerDeploymentVersionStatus.WORKER_DEPLOYMENT_VERSION_STATUS_RAMPING:
        return VersionState.RAMPING
    drainage = info.drainage_info.status
    if drainage == VersionDrainageStatus.VERSION_DRAINAGE_STATUS_DRAINING:
        return VersionState.DRAINING
    if drainage == VersionDrainageStatus.VERSION_DRAINAGE_STATUS_DRAINED:
        return VersionState.DRAINED
    return VersionState.INACTIVE


async def _describe(client: Client, version: Version) -> VersionState:
    deployment, build_id = version
    request = DescribeWorkerDeploymentVersionRequest(
        namespace=client.namespace,
        deployment_version=WorkerDeploymentVersion(deployment_name=deployment, build_id=build_id),
    )
    try:
        response = await client.workflow_service.describe_worker_deployment_version(request)
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:
            return VersionState.NOT_FOUND
        raise
    return state_of(response)


def temporal_drainage(connection: Callable[[], TemporalConnection], settings: Settings) -> DrainageLookup:
    """Return a lookup of each version's state in its project's namespace; it raises while Temporal cannot be asked."""

    async def lookup(versions: Sequence[Version]) -> dict[Version, VersionState]:
        if not versions:
            return {}
        async with asyncio.timeout(TEMPORAL_TIMEOUT_S):
            found = {}
            for version in versions:
                client = await connection().client(deployment_namespace(settings.temporal, version[0]))
                found[version] = await _describe(client, version)
            return found

    return lookup


async def open_runs_by_version(session: AsyncSession) -> dict[tuple[str, str], int]:
    """Count the open runs by (project, worker version)."""
    query = (
        select(Project.name, Run.worker_version, func.count())
        .join(Project, Run.project_id == Project.id)
        .where(Run.status.in_(OPEN), Run.worker_version.is_not(None))
        .group_by(Project.name, Run.worker_version)
    )
    return {(name, str(version)): count for name, version, count in (await session.execute(query)).all()}


def _unused_pins(settings: Settings, found: list[Generation]) -> list[PinOut]:
    factory = {g.factory for g in found}
    projects = {item for g in found for item in g.home_pins()}
    return [
        PinOut(path=pin.label, sha=pin.sha, project=pin.project)
        for pin in pins.on_disk(settings.pinned_dir)
        if (pin.sha not in factory if pin.project is None else (pin.project, pin.sha) not in projects)
    ]


def _workers(generation: Generation, live: dict[str, ProcessRecord]) -> list[WorkerProcessOut]:
    """Return the generation's two worker processes, plus a pin's before the split, its one worker, while it runs."""
    control, runner, single = worker_names(generation)
    found = [(control, "control"), (runner, "runner")]
    if single in live:
        found = [(single, "worker"), *found]
    out = []
    for name, role in found:
        record = live.get(name)
        out.append(
            WorkerProcessOut(name=name, role=role, running=record is not None, pid=record.pid if record else None)
        )
    return out


def _project_versions(generation: Generation) -> list[tuple[str, str, str, bool]]:
    """Return (project, home SHA, build id, built in) of each version it serves: current, draining, then built-in ones."""
    found = [(p, home, generation.build_id(p) or "", False) for p, home in sorted(generation.projects.items())]
    for project, shas in sorted(generation.draining.items()):
        found += [(project, sha, version_id(generation.factory, config), False) for sha, config in sorted(shas.items())]
    factory = generation.factory
    found += [(p, factory, version_id(factory, config), True) for p, config in sorted(generation.builtins.items())]
    return found


async def list_versions(settings: Settings, session: AsyncSession, drainage: DrainageLookup) -> VersionsOut:
    directory = generations.generations_dir(settings.data_dir)
    found = generations.all_generations(directory)
    live = process_records.live_records(process_records.run_dir(settings.data_dir))
    open_runs = await open_runs_by_version(session)
    states: dict[Version, VersionState] | None
    temporal_error = None
    try:
        states = await drainage([v for g in found for v in g.versions()])
    except (RPCError, RuntimeError, OSError, TimeoutError) as exc:
        states, temporal_error = None, f"cannot ask Temporal: {exc or type(exc).__name__}"
    out: list[GenerationOut] = []
    for generation in reversed(found):
        projects = []
        for project, home, build, built_in in _project_versions(generation):
            deployment = builtin_queue(project) if built_in else workflow_queue(project)
            state = None if states is None else states.get((deployment, build))
            runs = open_runs.get((project, build), 0)
            projects.append(
                ProjectVersionOut(
                    project=project, home_sha=home, version_id=build, built_in=built_in, state=state, open_runs=runs
                )
            )
        workers = _workers(generation, live)
        first = next((w for w in workers if w.running), None)
        out.append(
            GenerationOut(
                id=generation.id,
                factory_sha=generation.factory,
                current=generation is found[-1],
                starting=not generations.started(directory, generation.id),
                worker_running=first is not None,
                worker_pid=next((w.pid for w in workers if w.running and w.role != "runner"), None),
                open_runs=sum(p.open_runs for p in projects),
                projects=projects,
                workers=workers,
            )
        )
    return VersionsOut(
        current_pin=pins.current_sha(settings.pinned_dir),
        generations=out,
        unused_pins=_unused_pins(settings, found),
        temporal_error=temporal_error,
    )
