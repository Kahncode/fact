"""Shared by the History tests: a chat's session run as its end leaves it, with its task, messages and outputs."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fact.core.conversation_models import TaskMessage
from fact.core.models import Project, Run, RunOutputRow
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from sqlalchemy import select
from task_repo import PROJECT

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)
ANSWERED = {"proposal": ("answered", {})}
DISCARDED = {"proposal": ("discarded", {})}


def planned(*created: str, edited: tuple[str, ...] = ()) -> dict[str, tuple[str | None, dict[str, Any]]]:
    """Return the outputs of a committed plan that created and edited those tasks."""
    return {"tasks": (None, {"created": {f"t{n}": key for n, key in enumerate(created)}, "edited": list(edited)})}


async def add_task(app: FastAPI, key: str, *, title: str = "", body: str = "", state: str = "closed") -> None:
    async with app.state.sessions() as session, session.begin():
        project = key.removeprefix("fact:").split("/")[0] if key.startswith("fact:") else PROJECT
        session.add(MirroredTask(key=key, project=project, title=title or key, body=body, state=state))


async def add_session(  # noqa: PLR0913 - the run's facts
    app: FastAPI,
    run_id: str,
    key: str,
    minutes: int,
    outcome: str | None = "succeeded",
    *,
    outputs: dict[str, tuple[str | None, dict[str, Any]]] | None = None,
    said: tuple[tuple[str, str], ...] = (),
    trigger: str = "plan",
    project: str = PROJECT,
) -> str:
    """Add a run of task `key` that ended `minutes` after `T0` (`outcome` None: still open), with what was said in it."""
    at = T0 + timedelta(minutes=minutes)
    async with app.state.sessions() as session, session.begin():
        project_id = await session.scalar(select(Project.id).where(Project.name == project))
        ended = {"status": "finished", "outcome": outcome, "ended_at": at} if outcome else {"status": "running"}
        run = {"id": run_id, "workflow_id": run_id, "project_id": project_id, "task_key": key, "trigger": trigger}
        session.add(Run(**run, **ended, workflow_type="plan", created_at=at - timedelta(seconds=30), started_at=at))
        await session.flush()
        for name, (state, data) in (outputs or {}).items():
            session.add(RunOutputRow(run_id=run_id, key=name, output_type=name, state=state, data=data))
        for n, (author_type, body) in enumerate(said):
            message = {"key": f"m{n}", "author_type": author_type, "author": "who", "source": "session", "body": body}
            when = at - timedelta(seconds=20 - n)
            session.add(TaskMessage(project_id=project_id, task_key=key, run_id=run_id, at=when, **message))
    return run_id
