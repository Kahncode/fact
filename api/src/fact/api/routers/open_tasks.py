"""
`GET /projects/{project}/open-tasks`: the project's open tasks from the mirror, for the worker's `read_open_tasks`.

The framework's `follow_ups` step checks a run's follow-ups against them in a read-only `dedupe` session before it
files any (`fact.sdk.follow_up_dedupe`), its human actions too. Each is an open issue of the project carrying
`type:human` (a human task, state `human`, whatever else it carries), `fact:idea`, `fact:planned` or `fact:ready` (its
state, the most binding label winning), with its key, title and the start of its body
(`BODY_START_CHARS`, `body_cut` saying the body goes on): enough to tell whether a follow-up is the same work. Most
recently updated first, at most `MAX_TASKS` of them, `omitted` counting the rest, so the answer fits the activity's
payload. Internal tasks (`fact:<project>/<name>`) are left out: a follow-up never adds to one. The worker only, as the
rest of the mirror's worker routes (`fact.api.routers.tasks`), or a run token of a run of that project
(`fact.api.auth.scope.require_run_project`).
"""

from typing import Annotated

from fact.api.auth import RUNNER
from fact.api.auth.policy import runner
from fact.api.auth.scope import require_run_project
from fact.api.deps import get_session
from fact.core.follow_ups import OpenTask, OpenTasks, OpenTaskState
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import HUMAN_LABEL, IDEA_LABEL, PLANNED_LABEL, READY_LABEL
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

router = APIRouter(prefix="/api/v1", dependencies=[RUNNER, runner(run=True)])

Session = Annotated[AsyncSession, Depends(get_session)]

BODY_START_CHARS = 600  # of each task's body: the start the `dedupe` session reads
MAX_TASKS = 300  # listed, most recently updated first; the rest are counted in `omitted`
# the state a label gives, the most binding first: a task labelled ready and idea is ready, and is never appended to;
# a human task is one whatever else it carries, as it is never ready
_STATES: tuple[tuple[str, OpenTaskState], ...] = (
    (HUMAN_LABEL, "human"),
    (READY_LABEL, "ready"),
    (PLANNED_LABEL, "planned"),
    (IDEA_LABEL, "idea"),
)


def _state(labels: list[str]) -> OpenTaskState | None:
    lowered = {name.lower() for name in labels}
    return next((state for label, state in _STATES if label in lowered), None)


def _open_task(row: MirroredTask, state: OpenTaskState) -> OpenTask:
    body = (row.body or "").strip()
    return OpenTask(
        key=row.key,
        title=row.title,
        state=state,
        body_start=body[:BODY_START_CHARS],
        body_cut=len(body) > BODY_START_CHARS,
    )


@router.get("/projects/{project}/open-tasks")
async def list_open_tasks(project: str, request: Request, session: Session) -> OpenTasks:
    """List the project's open ideas, planned and ready tasks from the mirror, most recently updated first."""
    await require_run_project(request, session, project)
    query = (
        select(MirroredTask)
        .where(MirroredTask.project == project, MirroredTask.state == "open", MirroredTask.repo.is_not(None))
        .where(MirroredTask.minimal.is_(False))
        .order_by(MirroredTask.updated_at.desc().nulls_last(), MirroredTask.key)
        .options(undefer(MirroredTask.body))
    )
    tasks = [_open_task(row, state) for row in await session.scalars(query) if (state := _state(row.labels or []))]
    return OpenTasks(tasks=tasks[:MAX_TASKS], omitted=max(0, len(tasks) - MAX_TASKS))
