"""
Deleting a project (`docs/spec/ui-settings.md`, Deleting a project): everything fact holds of it goes, GitHub stays.

`delete_rows` removes, in the caller's transaction, the project's notifications, its runs with their steps, outputs, scores,
upgrade restarts, lost-run records and conversation messages, its instructions for a next run (`pending_instructions`), its rows in the task mirror (through `fact.api.mirror.store.delete`, after its runs,
then `derived.refresh` recomputes what the others wait on of them), the task cursors of repositories no other project syncs,
its people's roles (`project_access`), its checks due (`push_checks`), its audit log rows, its repositories and the project row. It refuses (`ProjectBusyError`) the factory project and a project with an open run; the project row
is locked first, so a run start (whose insert references it) cannot slip in between the check and the delete.

Once committed, `forget_files` deletes its runs' artifacts and step logs and `delete_schedules` its scheduled tasks'
Temporal Schedules (`fact-schedule-<project>-*`), each best effort: a failure is logged, the rows are gone anyway, and
the next task sync pass deletes any `fact-schedule-*` Schedule without a row.
"""

import asyncio
import shutil
from dataclasses import dataclass, field

from fact.api.events import ChangeEvent, ChangeType, Publisher
from fact.api.mirror import store
from fact.api.mirror.affected import references
from fact.api.mirror.derived import refresh
from fact.api.run_counts import ACTIVE
from fact.api.schedule_firing import wanted_schedules
from fact.api.temporal import TemporalConnection, connect_temporal
from fact.core.access_models import ProjectAccess
from fact.core.artifacts import STEP_LOGS, ArtifactStore, run_prefix
from fact.core.audit_models import AuditEntry, PoolAuditEntry
from fact.core.benchmarks import BenchmarkFill, BenchmarkPoint, BenchmarkRun, BenchmarkState, BenchmarkTask
from fact.core.conversation_models import PendingInstruction, TaskMessage
from fact.core.exposures import RunExposure
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project, Repository, Run, RunOutputRow, Step
from fact.core.push_models import PushCheck
from fact.core.recovery_models import LostRun
from fact.core.runner_models import GitHubDispatch, RunToken
from fact.core.schedule_config import temporal_schedule_id
from fact.core.score_models import RunScore
from fact.core.scorers import ScorerRow
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask, TaskCursor
from fact.core.version_models import UpgradeRestart
from sqlalchemy import Delete, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)


class ProjectBusyError(Exception):
    """The project cannot be deleted now: the factory project, or one with an open run."""


@dataclass
class DeletedProject:
    """What a delete removed: the hints to publish and the files to forget once it commits."""

    id: int
    name: str
    runs: list[str] = field(default_factory=list)
    notifications: list[int] = field(default_factory=list)


async def open_runs(session: AsyncSession, project_id: int) -> int:
    """Count the project's runs queued, running or waiting, its built-in workflows' included."""
    query = select(func.count(Run.id)).where(Run.project_id == project_id, Run.status.in_(ACTIVE))
    return int(await session.scalar(query) or 0)


async def delete_rows(session: AsyncSession, project: Project) -> DeletedProject:
    """Delete every row of `project` (locked by the caller); `ProjectBusyError` for factory or an open run."""
    if project.name == FACTORY_PROJECT:
        msg = "The factory project is never deleted"
        raise ProjectBusyError(msg)
    if count := await open_runs(session, project.id):
        msg = f"Project {project.name} has {count} open run(s): pause it and wait until they end"
        raise ProjectBusyError(msg)
    runs = select(Run.id).where(Run.project_id == project.id)
    deleted = DeletedProject(project.id, project.name, runs=list(await session.scalars(runs)))
    about = (Notification.project_id == project.id) | Notification.run_id.in_(runs)
    deleted.notifications = list(await session.scalars(select(Notification.id).where(about)))
    await _bulk(session, delete(Notification).where(about))
    for model in (
        UpgradeRestart,
        RunOutputRow,
        Step,
        TaskMessage,
        GitHubDispatch,
        RunToken,
        RunExposure,
        PoolAuditEntry,
    ):
        await _bulk(session, delete(model).where(model.run_id.in_(runs)))
    await _bulk(session, delete(RunScore).where(RunScore.run_id.in_(runs) | RunScore.scoring_run_id.in_(runs)))
    await _bulk(session, delete(LostRun).where(LostRun.run_id.in_(runs) | LostRun.restart_run_id.in_(runs)))
    await _bulk(session, delete(PendingInstruction).where(PendingInstruction.project_id == project.id))
    await _bulk(session, delete(ScorerRow).where(ScorerRow.project_id == project.id))
    await _bulk(session, delete(BenchmarkRun).where(BenchmarkRun.run_id.in_(runs)))
    for model in (BenchmarkPoint, BenchmarkFill, BenchmarkState, BenchmarkTask):
        await _bulk(session, delete(model).where(model.project_id == project.id))
    await _bulk(session, delete(Run).where(Run.project_id == project.id))
    await _delete_mirror(session, project.name)  # after its runs: the rows they reference go with them
    await _bulk(session, delete(ProjectAccess).where(ProjectAccess.project_id == project.id))
    await _bulk(session, delete(PushCheck).where(PushCheck.project_id == project.id))
    await _bulk(session, delete(AuditEntry).where(AuditEntry.project_id == project.id))
    await _bulk(session, delete(Repository).where(Repository.project_id == project.id))
    await _bulk(session, delete(Project).where(Project.id == project.id))
    session.add(PushCheck(due_at=utcnow()))  # what waited in it waits on no device any more
    return deleted


async def _bulk(session: AsyncSession, statement: Delete) -> None:
    await session.execute(statement.execution_options(synchronize_session=False))


async def _delete_mirror(session: AsyncSession, name: str) -> None:
    """Delete the project's mirror rows and the task cursors of repositories only it syncs; recompute the rest."""
    mine = await _repos_of(session, name)
    gone, named = set[str](), set[str]()
    for row in list(await session.scalars(select(MirroredTask).where(MirroredTask.project == name))):
        gone.add(row.key)
        named |= references(row)
        await store.delete(session, row)
    await refresh(session, gone, named)
    others = await _repos_of(session, None, besides=name)
    if gone := mine - others:
        await _bulk(session, delete(TaskCursor).where(func.lower(TaskCursor.repo).in_(gone)))


async def _repos_of(session: AsyncSession, name: str | None, besides: str | None = None) -> set[str]:
    """
    Return the repositories (lower-cased) project `name` may sync, or every other project's than `besides`.

    Its home, its repositories and those of its mirrored tasks (its task repository): the config, which names the
    task repository, is not read here, as it may be on GitHub.
    """
    homes = select(Project.home_repo)
    repos = select(Repository.full_name).join(Project, Project.id == Repository.project_id)
    tasks = select(MirroredTask.repo).where(MirroredTask.repo.is_not(None))
    if name is not None:
        homes, repos = homes.where(Project.name == name), repos.where(Project.name == name)
        tasks = tasks.where(MirroredTask.project == name)
    else:
        homes, repos = homes.where(Project.name != besides), repos.where(Project.name != besides)
        tasks = tasks.where(MirroredTask.project.is_not(None), MirroredTask.project != besides)
    found: set[str] = set()
    for query in (homes, repos, tasks):
        found.update(r.lower() for r in await session.scalars(query) if r)
    return found


def publish(broker: Publisher, deleted: DeletedProject) -> None:
    """Tell the open pages what went: the project, its runs and its notifications (bulk deletes are not tracked)."""
    hints = [ChangeEvent(type=ChangeType.PROJECT, id=str(deleted.id), project=deleted.name)]
    hints += [ChangeEvent(type=ChangeType.RUN, id=r, project=deleted.name, run=r) for r in deleted.runs]
    hints += [ChangeEvent(type=ChangeType.NOTIFICATION, id=str(n), project=deleted.name) for n in deleted.notifications]
    for hint in hints:
        broker.publish(hint)


async def forget_files(artifacts: ArtifactStore, settings: Settings, run_ids: list[str]) -> None:
    """Delete each run's artifacts and the step logs this machine kept of it; a failure is logged, the rest go on."""
    logs = settings.data_dir / STEP_LOGS
    for run_id in run_ids:
        try:
            await asyncio.to_thread(artifacts.delete_prefix, run_prefix(run_id))
            if (folder := logs / run_id).is_dir():
                await asyncio.to_thread(shutil.rmtree, folder)
        except Exception as exc:  # noqa: BLE001 (best effort: the rows are gone already)
            log.warning("project_delete_files_failed", run_id=run_id, error=str(exc))


async def delete_schedules(
    temporal: TemporalConnection, sessions: async_sessionmaker[AsyncSession], project: str
) -> list[str]:
    """
    Delete the project's Temporal Schedules (`fact-schedule-<project>-*`); return their ids.

    A Schedule some other project's row still asks for (`a` + `b-c` and `a-b` + `c` share an id) is kept.
    """
    try:
        async with sessions() as session:
            keep = set(await wanted_schedules(session))
        client = await connect_temporal(temporal)
        prefix = temporal_schedule_id(project, "")
        deleted = []
        async for listed in await client.list_schedules():
            if listed.id.startswith(prefix) and listed.id not in keep:
                await client.get_schedule_handle(listed.id).delete()
                deleted.append(listed.id)
    except Exception as exc:  # noqa: BLE001 (best effort: the next sync pass deletes Schedules without a row)
        log.warning("project_delete_schedules_failed", project=project, error=str(getattr(exc, "detail", exc)))
        return []
    log.info("project_schedules_deleted", project=project, deleted=deleted)
    return deleted
