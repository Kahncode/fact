"""The two rules of which runs count (`fact.api.counted_runs`), on a chat's run stopped before it started."""

from datetime import UTC, datetime, timedelta

from fact.api.run_counts import run_histories
from fact.core.models import Project, Run
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

PROJECT = "fact"
KEY = f"fact:{PROJECT}/plan-1"
T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)


def _planning_run(project_id: int, workflow_id: str, *, created: datetime, started: datetime | None) -> Run:
    return Run(
        workflow_id=workflow_id,
        project_id=project_id,
        task_key=KEY,
        workflow_type="plan",
        trigger="plan",
        status="finished",
        outcome="stopped",
        created_at=created,
        started_at=started,
        ended_at=created + timedelta(minutes=1),
    )


async def test_a_chats_run_stopped_before_it_started_counts_for_the_scheduler_alone(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        project_id = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        assert project_id is not None
        draft = _planning_run(project_id, "draft", created=T0, started=T0)
        never_started = _planning_run(project_id, "never-started", created=T0 + timedelta(hours=1), started=None)
        session.add_all([draft, never_started])
        await session.commit()
        history = (await run_histories(session, PROJECT, KEY))[PROJECT, KEY]

    chats = (await client.get(f"/api/v1/projects/{PROJECT}/chats")).json()

    assert [run.run_id for run in history] == [never_started.id, draft.id]
    assert [(chat["key"], chat["run_id"]) for chat in chats] == [(KEY, draft.id)]
