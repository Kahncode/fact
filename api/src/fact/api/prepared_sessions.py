"""
A chat's session prepared while the person types (`fact.core.prepared_sessions`): asking for one, and taking it.

`prepare` builds the input of the run the chat's first message would start, as `start_task` would, under a run id it
reserves, and starts `fact.prepare_session` on the run's workflow queue: a new planning chat (its task a placeholder, its
clones on `PREPARED_BRANCH`), a task's chat (a draft's, or a task with no planning run yet), an AI edit whose task
exists, a gate's chat (`gate_chat`, fact's built-in workflow, kept under the gated run's project); a built-in workflow's on
its project's `builtin-<project>` queue. It answers False, preparing
nothing, when the pool its start would take is a `github` one, paused or without a free slot, for a chat whose run is open, and anything it cannot
read: it is best effort, and the first message prepares the session itself then. One per person and project: a fresh
one of the same chat is kept; one of another chat, or a stale one, is replaced. A replaced session's workflow is left to
remove its workspace once its time is up, as for one nobody took.

`take` is the first message's: the fresh row of the same chat (workflow and task) goes, its run id is the run's, and
the run starts on the pool the workspace was prepared on.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from fact.api.ai_edit import current_task
from fact.api.chat_choices import start_pick
from fact.api.planning_sessions import latest_draft
from fact.api.projects import registered_ref
from fact.api.run_start import FoundTask, active_run_id, run_input, workflow_type
from fact.api.run_start_checks import _planning
from fact.api.run_start_find import task_to_start
from fact.api.start_pools import Prepared, pick_prepared, start_loads
from fact.api.start_task import RunStart
from fact.api.task_ref import TaskCheck, project_files
from fact.api.temporal import connect_temporal
from fact.api.version_needs import RunVersion, workflow_needs
from fact.core.activity_contract import workflow_queue
from fact.core.builtin_workflows import builtin_queue
from fact.core.db import changed_rows
from fact.core.logging import get_logger
from fact.core.model_columns import new_id
from fact.core.models import Project
from fact.core.prepared_session_models import PreparedSession
from fact.core.prepared_sessions import (
    PREPARE_TIMEOUT,
    PREPARE_WORKFLOW,
    PREPARED_BRANCH,
    PREPARED_TTL,
    PrepareInput,
    prepare_workflow_id,
)
from fact.core.tasks import internal_key
from fact.core.temporal_namespaces import project_namespace
from fact.core.types import RunInput, Task
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)

ChatWorkflow = Literal["chat", "edit", "gate_chat"]  # the project's chat, AI edit, a gate's chat
PLACEHOLDER = "prepared"  # a new chat's task, until its first message creates it
NO_USER = 0  # whoever has no `users` row (a local sign-in): one person


def person(user_id: int | None) -> int:
    """Return the person a prepared session is kept for: their user id, else `NO_USER`."""
    return NO_USER if user_id is None else user_id


def _fresh(row: PreparedSession, now: datetime) -> bool:
    return now - row.created_at < PREPARED_TTL


async def _found(
    state: State, session: AsyncSession, project: str, workflow: ChatWorkflow, key: str | None
) -> tuple[FoundTask, str | None] | None:
    """Return the chat's task as its start would find it, and its key (None: a new chat); None when there is none."""
    if workflow == "edit":
        task = await current_task(session, project)
        if task is None:
            return None  # a new edit: its task is made by its first message
        key, body = task.key, RunStart(task_key=task.key, project=task.project, override_deps=True)
        return await task_to_start(state.settings, session, body, plan=True, workflow=None), key
    if workflow == "gate_chat" and key is not None:  # a gate's chat: its task is the project's, made as its page opened
        body = RunStart(task_key=key, project=project, override_deps=True, handoff=False)
        return await task_to_start(state.settings, session, body, plan=True, workflow=None), key
    if key is not None:
        body = RunStart(task_key=key, project=project, override_deps=True)
        return await task_to_start(state.settings, session, body, plan=True, workflow=None), key
    ref = await registered_ref(session, project, onboarding=False)
    if ref is None:
        return None
    config, workflows = await project_files(state.settings, ref)
    task = Task(key=internal_key(project, PLACEHOLDER), id=PLACEHOLDER, title="")
    return _planning(FoundTask(ref, config, TaskCheck(task=task, missing_deps=[]), workflows)), None


async def _run(state: State, session: AsyncSession, found: FoundTask, key: str | None, run_id: str) -> RunInput | None:
    """Return the input of the chat's first run; None when the pool it would start on cannot prepare it now."""
    project = await session.scalar(select(Project).where(Project.name == found.ref.name))
    if project is None:
        return None
    loads = await start_loads(session, found)
    known = await workflow_needs(session, RunVersion(project.id, found.built_in), workflow_type(found))
    chat = await start_pick(session, project, known, key or found.check.task.key, None, loads)
    pool = pick_prepared(found, loads, chat.needs)
    if pool is None:
        return None
    draft = await latest_draft(session, project.id, key) if key is not None else None
    spec = run_input(
        found,
        run_id,
        pool,
        idle_stop=state.settings.interactive.idle_stop,
        proposal=draft.proposal if draft else None,
        resumed_session=draft.saved if draft else None,
    )
    if key is None:
        repos = [r.model_copy(update={"branch": PREPARED_BRANCH}) for r in spec.repos]
        spec = spec.model_copy(update={"repos": repos})
    return spec


@dataclass(frozen=True)
class Chat:
    """A person's chat in a project: `chat`, `edit` or `gate_chat`, and its task (`key`: a task's or a gate's; None: new)."""

    project: str
    user: int
    workflow: ChatWorkflow
    key: str | None = None


def _same(row: PreparedSession, chat: Chat) -> bool:
    """Whether the prepared session is the chat's: the same workflow and task (a project has one AI edit)."""
    return row.workflow == chat.workflow and (chat.workflow == "edit" or row.task_key == chat.key)


async def _keep(session: AsyncSession, chat: Chat, now: datetime) -> bool:
    """Whether the person has a fresh prepared session of this chat; one of another chat, or a stale one, is removed."""
    row = await session.scalar(
        select(PreparedSession).where(PreparedSession.project == chat.project, PreparedSession.user_id == chat.user)
    )
    if row is not None and _fresh(row, now) and _same(row, chat):
        return True
    if row is not None:
        await session.delete(row)
        await session.commit()
    return False


async def _input(state: State, session: AsyncSession, chat: Chat) -> tuple[PrepareInput, str | None, str, str] | None:
    """
    Return what `fact.prepare_session` gets, the chat's task key, the run's project and its workflow queue.

    None: nothing to prepare.
    """
    found_key = await _found(state, session, chat.project, chat.workflow, chat.key)
    if found_key is None:
        return None
    found, key = found_key
    if key is not None and await active_run_id(session, found.ref.name, key):
        return None  # its run is open: the chat is no draft
    spec = await _run(state, session, found, key, new_id())
    if spec is None:
        return None
    queue = builtin_queue(found.ref.name) if found.built_in else workflow_queue(found.ref.name)
    return PrepareInput(run=spec, workflow=workflow_type(found)), key, found.ref.name, queue


async def prepare(state: State, session: AsyncSession, chat: Chat) -> bool:
    """Prepare the person's session of the chat; whether one is prepared (kept, or started now)."""
    now = datetime.now(UTC)
    if await _keep(session, chat, now):
        return True
    try:
        made = await _input(state, session, chat)
    except Exception as exc:  # noqa: BLE001 - best effort: the first message prepares the session itself
        log.info("prepare_skipped", project=chat.project, error=str(exc))
        await session.rollback()
        made = None
    if made is None:
        return False
    spec, key, owner, queue = made
    row = PreparedSession(
        run_id=spec.run.run_id,
        project=chat.project,
        user_id=chat.user,
        workflow=chat.workflow,
        task_key=key,
        pool=spec.run.runner_pool,
        created_at=now,
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:  # another tab asked at the same moment: its session is the one
        await session.rollback()
        return True
    return await _start(state, session, row, spec, (owner, queue))


async def _start(
    state: State, session: AsyncSession, row: PreparedSession, spec: PrepareInput, where: tuple[str, str]
) -> bool:
    """Start `fact.prepare_session` on the run's (project, workflow queue); a start that fails removes the row."""
    owner, queue = where
    try:
        client = await connect_temporal(state.temporal, project_namespace(owner))
        await client.start_workflow(
            PREPARE_WORKFLOW,
            spec,
            id=prepare_workflow_id(row.run_id),
            task_queue=queue,
            execution_timeout=PREPARE_TIMEOUT,
        )
    except Exception as exc:  # noqa: BLE001 - Temporal out of reach: nothing is prepared
        log.warning("prepare_not_started", run_id=row.run_id, error=str(exc))
        await session.execute(delete(PreparedSession).where(PreparedSession.run_id == row.run_id))
        await session.commit()
        return False
    log.info("prepare_started", run_id=row.run_id, project=row.project, workflow=row.workflow, task_key=row.task_key)
    return True


async def take(
    session: AsyncSession, project: str, user: int | None, workflow: ChatWorkflow, key: str | None
) -> Prepared | None:
    """Take the person's fresh prepared session of this chat, for the run to start; None without one."""
    row = await session.scalar(
        select(PreparedSession).where(PreparedSession.project == project, PreparedSession.user_id == person(user))
    )
    if row is None or row.workflow != workflow or row.task_key != key or not _fresh(row, datetime.now(UTC)):
        return None
    deleted = await changed_rows(session, delete(PreparedSession).where(PreparedSession.run_id == row.run_id))
    await session.commit()
    return Prepared(row.run_id, row.pool) if deleted else None  # another start took it first
