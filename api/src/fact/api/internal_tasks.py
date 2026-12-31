"""
Internal tasks fact creates itself (`docs/spec/glossary.md`, Tasks): a body, a work type, a priority, a workflow.

`create_internal_task` adds one to a project's task mirror as `fact:<project>/<name>`, its row its truth. It is ready
from its creation until it is closed (`fact.api.mirror.compute.is_ready`), and has no cron, which is what tells it from
a scheduled task: every run of it shares the task's branch and gets the handoff note its last run left, as an issue's
do, and the task sync never touches its row. There is no route for it yet.
"""

from datetime import UTC, datetime
from typing import Any

from fact.api.mirror.derived import refresh
from fact.api.mirror.store import find_bare, link_runs
from fact.core.logging import get_logger
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import internal_key, parse_key
from fact.core.types import Complexity, Priority, TaskType
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


class InternalTaskExistsError(ValueError):
    """The project already has a task under that key."""


async def create_internal_task(  # noqa: PLR0913 - the task's own fields, all by keyword
    session: AsyncSession,
    project: str,
    name: str,
    *,
    title: str,
    body: str,
    work_type: TaskType,
    priority: Priority = "medium",
    workflow: str | None = None,
    labels: list[str] | None = None,
    complexity: Complexity | None = None,
    chat_about: dict[str, Any] | None = None,
) -> MirroredTask:
    """
    Create internal task `fact:<project>/<name>`, ready at once, and commit it; return its row.

    `workflow` is the one its runs take (an AI edit's session task: `edit`); None: its project's `route` hook routes
    each run. `labels` and `complexity`: a benchmark task's, copied (`fact.api.benchmark_tasks`).
    `chat_about`: a session task's, what its chat was opened on (`fact.api.chat_about`).
    Raises ValueError when the key is not valid, and `InternalTaskExistsError` when the mirror already has it.
    """
    key = internal_key(project, name)
    parse_key(key)  # a name no key can hold raises ValueError
    if await find_bare(session, key) is not None:
        msg = f"task {key} already exists"
        raise InternalTaskExistsError(msg)
    now = datetime.now(UTC)
    row = MirroredTask(
        key=key,
        project=project,
        repo=None,
        minimal=False,
        title=title,
        state="open",
        labels=list(labels or []),
        priority=priority,
        complexity=complexity,
        work_type=work_type,
        body=body,
        workflow=workflow,
        chat_about=chat_about,
        links=[],
        waiting_on=[],
        synced_at=now,
        relations_synced_at=now,
    )
    session.add(row)
    await link_runs(session, [row])
    await refresh(session, [key])
    await session.commit()
    log.info("internal_task_created", task_key=key, workflow=workflow)
    return row
