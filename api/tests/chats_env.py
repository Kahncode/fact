"""Shared by the Chats list's tests: start a chat, say something in it, add one that changes `.fact/` alone."""

from datetime import UTC, datetime, timedelta

from fact.core.conversation_models import TaskMessage
from fact.core.models import Project, Run, RunOutputRow
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import new_task
from sqlalchemy import select
from task_repo import PROJECT

T0 = datetime(2026, 12, 1, 9, tzinfo=UTC)
FACT_CHANGE = {"fact_pr": {"title": "chore: a check", "body": "It checks."}, "create": [], "commit_title": ""}
OPENED = {"prs": [{"repo": "acme/home", "number": 12, "url": "https://github.test/acme/home/pull/12"}]}


async def say(app: FastAPI, run_id: str, author_type: str, body: str, minutes: int) -> None:
    """Record a message of the run's task said `minutes` after `T0`."""
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        session.add(
            TaskMessage(
                project_id=run.project_id,
                task_key=run.task_key,
                run_id=run_id,
                key=f"m{minutes}",
                author_type=author_type,
                author="Plan" if author_type == "agent" else "you",
                source="session",
                body=body,
                at=T0 + timedelta(minutes=minutes),
            )
        )
        await session.commit()


async def start_chat(app: FastAPI, client: AsyncClient, minutes: int, said: str | None = "Here is the plan.") -> dict:
    """Start a New task whose planner said `said` `minutes` after `T0` (nothing: it is answering)."""
    started = await new_task(client, f"Chat at {minutes}")
    if said is not None:
        await say(app, started["run"]["run_id"], "agent", said, minutes)
    return started


async def add_fact_chat(app: FastAPI, number: int, *, outcome: str | None) -> str:
    """Add a chat's run whose proposal is a `.fact/` PR alone, open (`outcome` None) or ended with `outcome` (its PR open); return its task key."""
    key = f"fact:{PROJECT}/plan-{number}00"  # past those the API numbers
    async with app.state.sessions() as session:
        acme = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        assert acme is not None
        run_id = f"fact-chat-{number}"
        session.add(
            Run(
                id=run_id,
                workflow_id=run_id,
                project_id=acme,
                task_key=key,
                workflow_type="chat",
                trigger="plan",
                status="finished" if outcome else "running",
                outcome=outcome,
                started_at=T0,
                created_at=T0 + timedelta(minutes=number),
            )
        )
        await session.flush()
        session.add(RunOutputRow(run_id=run_id, key="proposal", output_type="proposal", data=FACT_CHANGE))
        if outcome == "succeeded":
            session.add(
                RunOutputRow(run_id=run_id, key="change_set", output_type="change_set", state="open", data=OPENED)
            )
        await session.commit()
    return key


async def run_of(app: FastAPI, key: str) -> str:
    async with app.state.sessions() as session:
        run_id = await session.scalar(select(Run.id).where(Run.task_key == key))
    assert run_id is not None
    return run_id
