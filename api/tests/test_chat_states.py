"""What a chat's session is doing, and what paused its run, in the Chats list's state and its Your turn count."""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from chats_env import FACT_CHANGE, T0, add_fact_chat, run_of, say, start_chat
from fact.core.capacity import GONE_AFTER
from fact.core.gates import SessionState, SessionStatus, WorkflowStatus
from fact.core.models import Project, Run, Step
from fact.core.settings import Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, planner_settings, planning_app
from scheduler_env import connect_runner
from sqlalchemy import select
from task_repo import PROJECT

CHATS = f"/api/v1/projects/{PROJECT}/chats"
COUNT = f"/api/v1/projects/{PROJECT}/chat-count"
POOL, MACHINE = f"{PROJECT}/local", "pc-1"


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield planner_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
def temporal() -> FakeTemporal:
    return FakeTemporal()


@pytest.fixture
async def app(settings: Settings, temporal: FakeTemporal) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, temporal) as application:
        await connect_runner(application.state, POOL, machine=MACHINE)
        yield application


def _doing(state: SessionState, output: dict[str, Any] | None = None) -> WorkflowStatus:
    """Return a status whose session is in `state`; it could commit, as before its commit started."""
    return WorkflowStatus(session=SessionStatus(stage_id="plan", state=state, can_commit=True, output=output))


async def _open(app: FastAPI, name: str, key: str, *, holds_slot: bool = False) -> None:
    """Add the open chat run `name` of task `key`, whose agent spoke last."""
    async with app.state.sessions() as session, session.begin():
        project = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        fields = {"workflow_type": "plan", "trigger": "plan", "status": "running", "started_at": T0}
        session.add(
            Run(id=name, workflow_id=name, project_id=project, task_key=key, holds_slot=holds_slot, pool=POOL, **fields)
        )
    await say(app, name, "agent", "The plan is complete.", 5)


async def test_a_chat_reads_what_its_session_is_doing_though_the_agent_spoke_last(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    results = f"fact:{PROJECT}/results-experiment.always.1"
    fact_chat = await add_fact_chat(app, 1, outcome=None)
    await say(app, await run_of(app, fact_chat), "agent", "Its checks pass.", 6)
    statuses = {
        "committing": _doing(SessionState.COMMITTING),
        "opening": _doing(SessionState.COMMITTING, {"fact_pr": {"title": "chore: a check"}}),
        "thinking": _doing(SessionState.THINKING),
        "applying": _doing(SessionState.APPLYING),
        "stopping": _doing(SessionState.STOPPING),
        "gone": WorkflowStatus(),
        "waiting": WorkflowStatus(session=SessionStatus(stage_id="plan", state=SessionState.WAITING)),
    }
    for number, name in enumerate([*statuses, "unread"], 100):
        await _open(app, name, f"gh:acme/app#{number}")
    async with app.state.sessions() as session, session.begin():
        session.add(MirroredTask(key=results, project=PROJECT, title=results, state="open"))
    await _open(app, "results", results)
    temporal.statuses = statuses | {
        "fact-chat-1": _doing(SessionState.COMMITTING, FACT_CHANGE),
        "results": _doing(SessionState.COMMITTING),
    }
    asked = await start_chat(app, client, 7, said=None)  # nobody spoke in it: its workflow is not asked
    ended = await add_fact_chat(app, 2, outcome="stopped")
    await say(app, await run_of(app, ended), "agent", "Stopped.", 8)

    listed = (await client.get(CHATS)).json()

    states = {chat["run_id"]: chat["state"] for chat in listed}
    assert states == {
        "committing": "committing_plan",
        "opening": "opening_pr",
        "thinking": "answering",
        "applying": "answering",
        "stopping": "saving_draft",
        "gone": "committing_plan",
        "waiting": "your_turn",
        "unread": "your_turn",
        "results": "opening_pr",
        await run_of(app, fact_chat): "opening_pr",
        asked["run"]["run_id"]: "answering",
        await run_of(app, ended): "draft",
    }
    assert sorted(temporal.queried) == sorted([*temporal.statuses, "unread"])
    assert (await client.get(COUNT)).json() == {"your_turn": list(states.values()).count("your_turn")}


async def test_a_paused_run_pauses_a_chat_going_on_by_itself_never_one_that_waits_on_the_person(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    for number, name in enumerate(("answering", "ready", "your_turn"), 100):
        await _open(app, name, f"gh:acme/app#{number}", holds_slot=True)
        async with app.state.sessions() as session, session.begin():
            step = {"status": "running", "started_at": T0, "executor": "agent", "pool": POOL, "machine_id": MACHINE}
            session.add(Step(run_id=name, stage_id="plan", **step))
    await say(app, "answering", "person", "Go on.", 9)
    temporal.statuses["ready"] = _doing(SessionState.WAITING)
    await connect_runner(app.state, POOL, machine=MACHINE, seen=datetime.now(UTC) - GONE_AFTER)

    chats = {chat["run_id"]: chat for chat in (await client.get(CHATS)).json()}

    assert {run_id: chat["state"] for run_id, chat in chats.items()} == {
        "answering": "paused",
        "ready": "ready_to_commit",
        "your_turn": "your_turn",
    }
    why = chats["answering"]["paused"]
    assert (why["cause"], why["machine_id"]) == ("runner_disconnected", MACHINE)
    assert [chats[run_id]["paused"] for run_id in ("ready", "your_turn")] == [None, None]
