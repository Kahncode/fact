"""The demo's server (`fact.api.demo`): a bundle served read only, signed out, with the clock at its moment."""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.demo.bundle import ARTIFACTS, DATABASE, HOME, Manifest, write_manifest
from fact.api.demo.server import READ_ONLY, DemoServer
from fact.core import clock, migrate
from fact.core.conversation_models import TaskMessage
from fact.core.enums import RunStatus, StepStatus
from fact.core.models import Project, Run, Step
from fact.core.settings import reset_settings
from fact.core.task_mirror_models import MirroredTask
from httpx import ASGITransport, AsyncClient
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session

AT = datetime(2026, 12, 13, 5, 30, tzinfo=UTC)
PROJECT_YAML = """name: fact
fact: ">=0.0.0"
repositories:
  - full_name: example/fact
    role: factory
"""


def _bundle(folder: Path) -> Path:
    """Write a made-up bundle: project `fact`, private and internal as a dev factory has it, a finished run, a running one and a chat."""
    folder.mkdir()
    url = URL.create("sqlite", database=(folder / DATABASE).as_posix())
    migrate.upgrade(URL.create("sqlite+aiosqlite", database=url.database))
    engine = create_engine(url)
    with Session(engine) as session, session.begin():
        project = Project(name="fact", home_repo="example/fact", path="/somewhere/else")
        session.add(project)
        session.flush()
        common = {"project_id": project.id, "workflow_type": "standard", "task_key": "gh:example/fact#1"}
        session.add_all(_chat(project.id))
        session.add_all([
            Run(id="done", workflow_id="wf-done", status=RunStatus.FINISHED, outcome="succeeded",
                created_at=AT - timedelta(days=3), started_at=AT - timedelta(days=3),
                ended_at=AT - timedelta(days=3) + timedelta(hours=1), **common),
            Run(id="going", workflow_id="wf-going", status=RunStatus.RUNNING,
                created_at=AT - timedelta(hours=1), started_at=AT - timedelta(hours=1), **common),
            Step(id="s1", run_id="done", stage_id="implement", executor="agent", attempt=1,
                 status=StepStatus.FINISHED, outcome="passed", started_at=AT - timedelta(days=3),
                 ended_at=AT - timedelta(days=3, minutes=-30)),
        ])  # fmt: skip
    engine.dispose()
    log = folder / ARTIFACTS / "runs" / "done" / "implement" / "1" / "output.log"
    log.parent.mkdir(parents=True)
    log.write_text("implemented it\n", encoding="utf-8")
    (folder / HOME / ".fact").mkdir(parents=True)
    (folder / HOME / ".fact" / "project.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    write_manifest(folder, Manifest(project="fact", at=AT))
    return folder


CHAT = "fact:fact/plan-1"


def _chat(project_id: int) -> list[object]:
    """Return a planning chat open at the moment, the planner's turn over: the person's turn."""
    return [
        MirroredTask(key=CHAT, project="fact", title="A new idea", body="Plan it", state="open",
                     created_at=AT - timedelta(minutes=20)),
        Run(id="planning", workflow_id="wf-planning", project_id=project_id, task_key=CHAT, workflow_type="plan",
            trigger="plan", status=RunStatus.WAITING, created_at=AT - timedelta(minutes=20),
            started_at=AT - timedelta(minutes=20)),
        TaskMessage(project_id=project_id, task_key=CHAT, run_id="planning", key="m1", author_type="agent",
                    author="Plan", source="session", body="Here is the plan.", at=AT - timedelta(minutes=10)),
    ]  # fmt: skip


def _contents(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture
async def demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[tuple[AsyncClient, Path]]:
    # the server makes its settings the process's (`isolate_settings`): the test's environment is given back after
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setenv("FACT_GITHUB_APP_ID", "12345")  # a secret of the shell the preview runs in: dropped
    bundle = await asyncio.to_thread(_bundle, tmp_path / "bundle")
    server = DemoServer(bundle)
    await server.start()
    try:
        async with AsyncClient(transport=ASGITransport(app=server), base_url="http://demo") as client:
            yield client, bundle
    finally:
        await server.stop()
        reset_settings()


async def test_signed_out_reads_the_project_and_its_runs(demo: tuple[AsyncClient, Path]) -> None:
    client, _ = demo
    project = await client.get("/api/v1/projects/fact")
    assert project.status_code == HTTPStatus.OK, project.text
    assert project.json()["visibility"] == "public"
    runs = await client.get("/api/v1/projects/fact/runs")
    assert {r["id"] for r in runs.json()} == {"done", "going", "planning"}
    log = await client.get("/api/v1/runs/done/stages/implement/attempts/1/output/log/stream")
    assert "implemented it" in log.text
    assert (await client.get("/api/v1/projects/fact/problems")).json() == []


@pytest.mark.parametrize("path", ["/", "/login"])
async def test_home_and_login_open_the_project(demo: tuple[AsyncClient, Path], path: str) -> None:
    client, _ = demo
    response = await client.get(path)
    assert response.status_code == HTTPStatus.TEMPORARY_REDIRECT
    assert response.headers["location"] == "/projects/fact"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_every_write_is_refused_and_the_bundle_never_changes(demo: tuple[AsyncClient, Path], method: str) -> None:
    client, bundle = demo
    before = _contents(bundle)
    response = await client.request(method, "/api/v1/projects/fact/pause")
    assert response.status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert response.json()["detail"] == READ_ONLY
    await client.get("/api/v1/projects/fact/runs")
    assert _contents(bundle) == before


async def test_the_clock_is_the_snapshots_moment(demo: tuple[AsyncClient, Path]) -> None:
    client, _ = demo
    version = (await client.get("/api/v1/version")).json()
    assert version["demo"] == {"project": "fact", "now": "2026-12-13T05:30:00Z"}
    assert clock.now() == AT
    insights = (await client.get("/api/v1/projects/fact/insights", params={"from": "2026-12-06T05:30:00Z"})).json()
    assert insights["to"] == "2026-12-13T05:30:00Z"  # "last 7 days" ends at the moment, not today
    assert insights["runs"] == len(["done", "going", "planning"])
    assert insights["days"][-1]["day"] == "2026-12-13"


async def test_the_server_holds_no_secret_and_reaches_no_temporal(demo: tuple[AsyncClient, Path]) -> None:
    client, _ = demo
    assert "FACT_GITHUB_APP_ID" not in os.environ
    status = await client.get("/api/v1/runs/going/status")
    assert status.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert json.loads(status.text)["detail"].startswith("Cannot reach Temporal")


async def test_a_chat_open_at_the_moment_is_listed_and_opens_without_temporal(demo: tuple[AsyncClient, Path]) -> None:
    client, _ = demo
    chats = await client.get("/api/v1/projects/fact/chats")
    assert chats.status_code == HTTPStatus.OK, chats.text
    assert [(c["key"], c["state"], c["unread"]) for c in chats.json()] == [(CHAT, "your_turn", False)]
    task = await client.get(f"/api/v1/projects/fact/tasks/{CHAT}")
    assert task.status_code == HTTPStatus.OK, task.text
    conversation = await client.get("/api/v1/runs/planning/conversation")
    assert [m["body"] for m in conversation.json()] == ["Here is the plan."]
    # its live state needs Temporal: the UI shows the chat without it
    assert (await client.get("/api/v1/runs/planning/session")).status_code == HTTPStatus.SERVICE_UNAVAILABLE


async def test_the_clock_runs_again_once_the_demo_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "environ", os.environ.copy())
    server = DemoServer(await asyncio.to_thread(_bundle, tmp_path / "bundle"))
    await server.start()
    await server.stop()
    reset_settings()
    assert clock.frozen_at() is None
    assert clock.now() > AT + timedelta(days=1)
