"""
The seeded API's onboarding project, for the Playwright scenario that answers its `configure` gate.

`widgets` (home `example/widgets`, which has no `.fact/` yet) is `onboarding`: registered and its task
`fact:_factory/onboard-widgets` opened as New project does, with its run in the factory project waiting at `configure`
once `detect` passed, the gate's inbox item open. Answering the gate moves the run on to its next stage (`move_on`),
as the `onboard` workflow would, and a project New project creates has its run recorded started at `detect`
(`record_start`).
"""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

import httpx
from fact.api.onboarding import open_task, register
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.onboarding import OnboardingChoices
from fact.core.settings import Settings
from fact.core.types import RunInput
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PROJECT = "widgets"
HOME = f"example/{PROJECT}"
GATE_ID = "configure-1"
RUN = {"workflow_id": f"seed-onboard-{PROJECT}", "workflow_type": "onboard"}
# the `onboard` workflow's stages (docs/spec/12-integrations.md, Onboarding a project)
MANIFEST = [
    {"id": "detect", "label": "Detect", "executor": "github"},
    {"id": "configure", "label": "Configure", "executor": "gate"},
    {"id": "scaffold", "label": "Scaffold", "executor": "shell"},
    {"id": "write", "label": "Write the config", "executor": "agent"},
    {"id": "check", "label": "Check", "executor": "shell", "loops_to": "write"},
    {"id": "review", "label": "Review", "executor": "gate"},
    {"id": "pr", "label": "Onboarding PR", "executor": "github"},
    {"id": "activate", "label": "Activate", "executor": "github"},
]
ONBOARD_TASKS = f"fact:{FACTORY_PROJECT}/onboard-"
STARTING: set[asyncio.Task[None]] = set()  # the starts being recorded, kept from the garbage collector
QUESTION = f"Configure {PROJECT}: its repositories, task source, runner pool."


def _ok(response: httpx.Response) -> Any:  # noqa: ANN401
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED}:
        msg = f"{response.request.method} {response.request.url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response.json()


async def _register(sessions: async_sessionmaker[AsyncSession], settings: Settings) -> str:
    """Register the project `onboarding` and open its task, as `POST /api/v1/projects` does; the task's key."""
    async with sessions() as session:
        await register(session, settings, PROJECT, HOME, "main")
        await session.commit()
        return (await open_task(session, PROJECT, HOME, OnboardingChoices())).key


async def seed_onboarding(
    client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    """Create `widgets` onboarding, its run past `detect` and waiting at `configure`, and the gate's inbox item."""
    key = await _register(sessions, settings)
    body = {"project": FACTORY_PROJECT, "task_key": key, **RUN}
    run = _ok(await client.post("/api/v1/run-records", json=body))
    started = datetime.now(UTC) - timedelta(minutes=2)
    update = {"status": "running", "manifest": MANIFEST, "started_at": started.isoformat()}
    _ok(await client.patch(f"/api/v1/runs/{run['id']}", json=update))
    detect = {"stage_id": "detect", "executor": "github", "started_at": started.isoformat()}
    step = _ok(await client.post(f"/api/v1/runs/{run['id']}/steps", json=detect))
    ended = (started + timedelta(seconds=20)).isoformat()
    _ok(
        await client.patch(
            f"/api/v1/steps/{step['id']}", json={"status": "finished", "outcome": "passed", "ended_at": ended}
        )
    )
    gate = {"stage_id": "configure", "executor": "gate", "started_at": ended}
    step = _ok(await client.post(f"/api/v1/runs/{run['id']}/steps", json=gate))
    outputs = {"gate_id": GATE_ID, "stage": "configure", "details": {"summary": QUESTION}}
    _ok(await client.patch(f"/api/v1/steps/{step['id']}", json={"status": "waiting", "outputs": outputs}))
    _ok(await client.patch(f"/api/v1/runs/{run['id']}", json={"status": "waiting"}))
    notification = {
        "run_id": run["id"],
        "dedupe_key": f"{run['id']}:gate:{GATE_ID}",
        "notification_type": "gate_waiting",
        "title": f"{key} waits for you at gate {GATE_ID} (configure)",
        "body": QUESTION,
    }
    _ok(await client.post("/api/v1/notifications", json=notification))


async def move_on(client: httpx.AsyncClient, run_id: str, stage: str) -> None:
    """Start the stage after `stage` in the run's manifest, as its workflow would once a gate is answered."""
    manifest = _ok(await client.get(f"/api/v1/runs/{run_id}"))["manifest"] or []
    ids = [each["id"] for each in manifest]
    if stage not in ids or ids.index(stage) + 1 >= len(ids):
        return
    following = manifest[ids.index(stage) + 1]
    body = {"stage_id": following["id"], "executor": following["executor"], "started_at": datetime.now(UTC).isoformat()}
    _ok(await client.post(f"/api/v1/runs/{run_id}/steps", json=body))


def record_start(client: Callable[[], httpx.AsyncClient], start: RunInput) -> None:
    """For an onboarding task's start, record its run started at `detect` as the workflow would, once it is stored."""
    if not start.task.key.startswith(ONBOARD_TASKS):
        return
    task = asyncio.get_running_loop().create_task(_started(client, start.run_id))
    STARTING.add(task)
    task.add_done_callback(STARTING.discard)


async def _started(client: Callable[[], httpx.AsyncClient], run_id: str) -> None:
    async with client() as api:
        for _ in range(50):  # the start's request commits the run after Temporal accepted it
            await asyncio.sleep(0.1)
            response = await api.get(f"/api/v1/runs/{run_id}")
            if response.status_code == HTTPStatus.OK:
                break
        now = datetime.now(UTC).isoformat()
        _ok(
            await api.patch(
                f"/api/v1/runs/{run_id}", json={"status": "running", "manifest": MANIFEST, "started_at": now}
            )
        )
        _ok(
            await api.post(
                f"/api/v1/runs/{run_id}/steps", json={"stage_id": "detect", "executor": "github", "started_at": now}
            )
        )


async def stop() -> None:
    """Cancel the starts still being recorded, before the seeded API resets (`seeded_api.SeededServer`)."""
    for task in STARTING:
        task.cancel()
    await asyncio.gather(*STARTING, return_exceptions=True)
