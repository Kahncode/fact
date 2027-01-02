"""
Deleting a project (`docs/spec/ui-settings.md`, Deleting a project): everything fact holds of it goes, GitHub stays.

`delete_rows` removes, in the caller's transaction, the project's notifications, its runs with their steps, outputs, scores,
upgrade restarts, lost-run records, chats' tokens, requests (another project's chats' about it too) and conversation messages, its instructions for a next run (`pending_instructions`), its rows in the task mirror (through `fact.api.mirror.store.delete`, after its runs,
then `derived.refresh` recomputes what the others wait on of them), the task cursors of repositories no other project syncs,
its people's roles (`project_access`), its pools' heartbeats, pauses and last grants (`pool_pauses`, `pool_grants`), its
scheduler lock and request (`pool_locks`, `pool_requests`), its prepared chat sessions, when each person last opened the
chats of its tasks and runs (`chat_reads`), its checks due (`push_checks`), its Insights' day summaries, its audit log rows, its repositories and the project row. Its pools' tokens are revoked, their rows
kept, so that the API can tell the runners still holding them. It refuses (`ProjectBusyError`) a project with an open run; the project row
is locked first, so a run start (whose insert references it) cannot slip in between the check and the delete.

Once committed, `forget_files` deletes its runs' artifacts and step logs and the files its chats' messages were not sent with, best effort: a failure is logged, the rows are
gone anyway. Its scheduled tasks' Temporal Schedules go with its namespace (`fact.api.temporal_namespaces`).
"""

import asyncio
import shutil
from dataclasses import dataclass, field

from fact.api.auth.pool_tokens import revoke_project
from fact.api.chat_uploads import forget_upload
from fact.api.events import ChangeEvent, ChangeType, Publisher
from fact.api.mirror import store
from fact.api.mirror.derived import refresh
from fact.api.mirror.links import load_links, references
from fact.core.access_models import ProjectAccess
from fact.core.analysis_models import AnalysisRequest
from fact.core.artifacts import STEP_LOGS, ArtifactStore, run_prefix
from fact.core.audit_models import AuditEntry, PoolAuditEntry
from fact.core.auth_models import ApiToken, ChatWriter
from fact.core.benchmarks import BenchmarkFill, BenchmarkPoint, BenchmarkRun, BenchmarkState, BenchmarkTask
from fact.core.chat_request_models import ChatGrant, ChatRequest
from fact.core.comparisons import Comparison, ComparisonTask
from fact.core.conversation_models import ChatRead, ChatUpload, PendingInstruction, TaskMessage
from fact.core.day_summary_models import DaySummary, ProjectDay
from fact.core.enums import OPEN_RUN_STATUSES
from fact.core.exposures import RunExposure
from fact.core.logging import get_logger
from fact.core.model_columns import utcnow
from fact.core.models import Notification, Project, Repository, Run, RunOutputRow, Step
from fact.core.pools import pool_key
from fact.core.prepared_session_models import PreparedSession
from fact.core.push_models import PushCheck
from fact.core.recovery_models import LostRun
from fact.core.runner_models import GitHubDispatch, PoolPause, RunToken
from fact.core.scheduler_models import PoolGrant, ProjectLock, ProjectRequest
from fact.core.score_models import RunScore, ScoringRunTarget
from fact.core.scorers import ScorerRow
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask, TaskCursor, TaskToRead
from fact.core.version_models import UpgradeRestart, VersionNeeds
from sqlalchemy import Delete, delete, func, select, union
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


class ProjectBusyError(Exception):
    """The project cannot be deleted now: it has an open run."""


@dataclass
class DeletedProject:
    """What a delete removed: the hints to publish and the files to forget once it commits."""

    id: int
    name: str
    runs: list[str] = field(default_factory=list)
    notifications: list[int] = field(default_factory=list)
    token_ids: list[int] = field(default_factory=list)  # its pools' tokens, revoked: to drop from `SeenTokens`
    uploads: list[str] = field(default_factory=list)  # its files whose message was not sent


async def open_runs(session: AsyncSession, project_ids: list[int]) -> dict[int, int]:
    """Count each project's runs queued, running or waiting, its built-in workflows' included; none: not listed."""
    query = select(Run.project_id, func.count(Run.id)).where(
        Run.project_id.in_(project_ids), Run.status.in_(OPEN_RUN_STATUSES)
    )
    return dict((await session.execute(query.group_by(Run.project_id))).all())


async def delete_rows(session: AsyncSession, project: Project) -> DeletedProject:
    """Delete every row of `project` (locked by the caller); `ProjectBusyError` for an open run."""
    if count := (await open_runs(session, [project.id])).get(project.id):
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
        ApiToken,
        ChatWriter,
        RunExposure,
        PoolAuditEntry,
    ):
        await _bulk(session, delete(model).where(model.run_id.in_(runs)))
    asked = (ChatRequest.project_id == project.id) | (ChatRequest.about_id == project.id)
    await _bulk(session, delete(ChatRequest).where(asked))
    given = (ChatGrant.project_id == project.id) | (ChatGrant.granted_project_id == project.id)
    await _bulk(session, delete(ChatGrant).where(given))
    await _bulk(session, delete(RunScore).where(RunScore.run_id.in_(runs) | RunScore.scoring_run_id.in_(runs)))
    given = ScoringRunTarget.run_id.in_(runs) | ScoringRunTarget.scoring_run_id.in_(runs)
    await _bulk(session, delete(ScoringRunTarget).where(given))
    await _bulk(session, delete(LostRun).where(LostRun.run_id.in_(runs) | LostRun.restart_run_id.in_(runs)))
    uploads = ChatUpload.project_id == project.id
    deleted.uploads = list(await session.scalars(select(ChatUpload.id).where(uploads)))
    await _bulk(session, delete(ChatUpload).where(uploads))
    await _bulk(session, delete(PendingInstruction).where(PendingInstruction.project_id == project.id))
    await _bulk(session, delete(AnalysisRequest).where(AnalysisRequest.project_id == project.id))
    await _bulk(session, delete(ScorerRow).where(ScorerRow.project_id == project.id))
    await _bulk(session, delete(BenchmarkRun).where(BenchmarkRun.run_id.in_(runs)))
    compared = select(Comparison.id).where(Comparison.project_id == project.id)
    await _bulk(session, delete(ComparisonTask).where(ComparisonTask.comparison_id.in_(compared)))
    for model in (Comparison, BenchmarkPoint, BenchmarkFill, BenchmarkState, BenchmarkTask, DaySummary, ProjectDay):
        await _bulk(session, delete(model).where(model.project_id == project.id))
    await _delete_by_name(session, project)  # before its runs and tasks, whose keys it reads
    used = select(Run.task_id).where(Run.project_id == project.id)
    kept = select(MirroredTask.key).where(MirroredTask.minimal.is_(True), MirroredTask.id.in_(used))
    unused = set(await session.scalars(kept))  # the minimal rows its runs may have been the last to need
    await _bulk(session, delete(Run).where(Run.project_id == project.id))
    await _delete_mirror(session, project.name, unused)  # after its runs: the rows they reference go with them
    deleted.token_ids = await revoke_project(session, project.name)
    await _bulk(session, delete(ProjectAccess).where(ProjectAccess.project_id == project.id))
    await _bulk(session, delete(PushCheck).where(PushCheck.project_id == project.id))
    await _bulk(session, delete(VersionNeeds).where(VersionNeeds.project_id == project.id))
    await _bulk(session, delete(AuditEntry).where(AuditEntry.project_id == project.id))
    await _bulk(session, delete(Repository).where(Repository.project_id == project.id))
    await _bulk(session, delete(Project).where(Project.id == project.id))
    session.add(PushCheck(due_at=utcnow()))  # what waited in it waits on no device any more
    return deleted


async def _bulk(session: AsyncSession, statement: Delete) -> None:
    await session.execute(statement.execution_options(synchronize_session=False))


async def _delete_by_name(session: AsyncSession, project: Project) -> None:
    """Delete the rows no foreign key ties to the project: by its name, its pools' keys and its tasks' keys."""
    # the project part compared whole: `LIKE` would take `_` as a wildcard and, on SQLite, ignore case
    owned = pool_key(project.name, "")
    for model in (PoolPause, PoolGrant):
        await _bulk(session, delete(model).where(func.substr(model.pool, 1, len(owned)) == owned))
    for model in (ProjectLock, ProjectRequest, PreparedSession):
        await _bulk(session, delete(model).where(model.project == project.name))
    tasks = select(MirroredTask.key).where(MirroredTask.project == project.name)
    keys = union(tasks, select(Run.task_key).where(Run.project_id == project.id))
    await _bulk(session, delete(ChatRead).where(ChatRead.task_key.in_(keys)))


async def _delete_mirror(session: AsyncSession, name: str, unused: set[str]) -> None:
    """Delete the project's mirror rows and the task cursors of repositories only it syncs; recompute the rest."""
    mine = await _repos_of(session, name)
    gone, named = set[str](), set(unused)
    rows = list(await session.scalars(select(MirroredTask).where(MirroredTask.project == name)))
    await load_links(session, rows)
    for row in rows:
        gone.add(row.key)
        named |= references(row)
        await store.delete(session, row)
    await refresh(session, gone, named)
    others = await _repos_of(session, None, besides=name)
    if gone := mine - others:
        await _bulk(session, delete(TaskCursor).where(func.lower(TaskCursor.repo).in_(gone)))
        await _bulk(session, delete(TaskToRead).where(TaskToRead.repo.in_(gone)))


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


async def forget_files(artifacts: ArtifactStore, settings: Settings, deleted: DeletedProject) -> None:
    """Delete each run's artifacts and the step logs this machine kept of it, then the uploads; a failure is logged."""
    logs = settings.data_dir / STEP_LOGS
    for run_id in deleted.runs:
        try:
            await asyncio.to_thread(artifacts.delete_prefix, run_prefix(run_id))
            if (folder := logs / run_id).is_dir():
                await asyncio.to_thread(shutil.rmtree, folder)
        except Exception as exc:  # noqa: BLE001 (best effort: the rows are gone already)
            log.warning("project_delete_files_failed", run_id=run_id, error=str(exc))
    for file in deleted.uploads:
        await forget_upload(artifacts, file)
