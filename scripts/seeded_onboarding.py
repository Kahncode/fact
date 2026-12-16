"""
The seeded API's onboarding project, for the Playwright scenario that answers its `review` gate.

`widgets` (home `example/widgets`, which has no `.fact/` yet) is `onboarding`: registered and its task
`fact:_factory/onboard-widgets` opened as New project does, with its run in the factory project waiting at `review`
once the stages before it passed, its `connect` gate open beside them, and both gates' inbox items open, each with its
card (`card`, `subject`) as the `onboard` workflow records it; `review`'s details the `.fact/` diff `fact-scaffold`
writes in an empty home (`project.yaml` with `extends: stock` and `repo.yaml`, `_scaffolded`). Answering `review` moves
the run on to its next stage (`move_on`), as the `onboard` workflow would (answering `connect` moves nothing), and a
project New project creates has its run recorded started at `detect` (`record_start`).
"""

import asyncio
import subprocess
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
from fact.api.onboarding import open_task, register
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.onboarding import OnboardingChoices, ScaffoldInput, ScaffoldResult
from fact.core.settings import Settings
from fact.core.types import RunInput
from fact.sdk.scaffold import scaffold
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PROJECT = "widgets"
HOME = f"example/{PROJECT}"
GATE_ID = "review-1"
RUN = {"workflow_id": f"seed-onboard-{PROJECT}", "workflow_type": "onboard"}
# the `onboard` workflow's stages (`factory/.fact/workflows/onboard.py`; docs/spec/12-integrations.md, Onboarding a
# project): no `configure` gate, as New project asks the choices
MANIFEST = [
    {"id": "detect", "label": "Detect the repository", "executor": "github"},
    {"id": "connect", "label": "Connect a runner", "executor": "gate"},
    {"id": "scaffold", "label": "Scaffold .fact/", "executor": "shell"},
    {"id": "write", "label": "Fill in the config", "executor": "agent"},
    {"id": "check", "label": "Check .fact/", "executor": "shell", "loops_to": "write"},
    {"id": "setup", "label": "Repository setup", "executor": "github"},
    {"id": "review", "label": "Review .fact/", "executor": "gate"},
    {"id": "ship", "label": "Onboarding PR", "executor": "github"},
    {"id": "activate", "label": "Activate the project", "executor": "github"},
]
PASSED = ("detect", "scaffold", "write", "check", "setup")  # the stages the seeded run went through
ONBOARD_TASKS = f"fact:{FACTORY_PROJECT}/onboard-"
STARTING: set[asyncio.Task[None]] = set()  # the starts being recorded, kept from the garbage collector
QUESTION = "Review the config fact wrote for this project. Nothing is on your default branch yet."
CONNECT_GATE_ID = "connect-1"
CONNECT_QUESTION = "This project needs a machine to run its tasks."
BESIDE = "connect"  # the stage opened beside the others: answering it starts no stage


def _ok(response: httpx.Response) -> Any:  # noqa: ANN401
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED}:
        msg = f"{response.request.method} {response.request.url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response.json()


def _scaffolded() -> ScaffoldResult:
    """Return what `fact-scaffold` writes in an empty home with New project's defaults: the `review` gate's diff."""
    with tempfile.TemporaryDirectory(prefix="seeded-onboarding-") as folder:
        clone = Path(folder)
        for args in (
            ["init", "-q", "-b", "main"],
            ["config", "user.name", "seed"],
            ["config", "user.email", "seed@example.com"],
            ["commit", "-q", "--allow-empty", "-m", "init"],  # `seed_home`'s first commit
            ["update-ref", "refs/remotes/origin/main", "HEAD"],
        ):
            subprocess.run(["git", *args], cwd=clone, check=True, capture_output=True)  # noqa: S603, S607
        return scaffold(clone, ScaffoldInput(project=PROJECT, home=HOME))


async def _register(sessions: async_sessionmaker[AsyncSession], settings: Settings) -> str:
    """Register the project `onboarding` and open its task, as `POST /api/v1/projects` does; the task's key."""
    async with sessions() as session:
        await register(session, settings, PROJECT, HOME, "main")
        await session.commit()
        return (await open_task(session, PROJECT, HOME, OnboardingChoices())).key


async def seed_onboarding(
    client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    """Create `widgets` onboarding, its run past the stages before `review` and waiting there, and the gate's item."""
    key = await _register(sessions, settings)
    body = {"project": FACTORY_PROJECT, "task_key": key, **RUN}
    run = _ok(await client.post("/api/v1/run-records", json=body))
    at = datetime.now(UTC) - timedelta(minutes=2)
    update = {"status": "running", "manifest": MANIFEST, "started_at": at.isoformat()}
    _ok(await client.patch(f"/api/v1/runs/{run['id']}", json=update))
    executors = {stage["id"]: stage["executor"] for stage in MANIFEST}
    for stage in PASSED:
        begun = {"stage_id": stage, "executor": executors[stage], "started_at": at.isoformat()}
        step = _ok(await client.post(f"/api/v1/runs/{run['id']}/steps", json=begun))
        at += timedelta(seconds=20)
        ended = {"status": "finished", "outcome": "passed", "ended_at": at.isoformat()}
        _ok(await client.patch(f"/api/v1/steps/{step['id']}", json=ended))
    connect = {"summary": CONNECT_QUESTION, "card": "connect", "subject": PROJECT}
    await _open_gate(
        client, run["id"], ("connect", CONNECT_GATE_ID), connect, key=key, at=at
    )  # first: review is the newest
    written = await asyncio.to_thread(_scaffolded)
    details = {
        "summary": QUESTION,
        "diff": written.diff,
        "written": written.written,
        "notes": "",
        "card": "review",
        "subject": PROJECT,
        "approve_label": "Open PR",
        "decline_label": "Request changes",
    }
    await _open_gate(client, run["id"], ("review", GATE_ID), details, key=key, at=at)
    _ok(await client.patch(f"/api/v1/runs/{run['id']}", json={"status": "waiting"}))


async def _open_gate(  # noqa: PLR0913 - the gate's run, task, stage and id, details and time
    client: httpx.AsyncClient, run_id: str, gate: tuple[str, str], details: dict[str, Any], *, key: str, at: datetime
) -> None:
    """Record a gate open as the worker does: its step waiting with its details, then its inbox item."""
    stage, gate_id = gate
    begun = {"stage_id": stage, "executor": "gate", "started_at": at.isoformat()}
    step = _ok(await client.post(f"/api/v1/runs/{run_id}/steps", json=begun))
    outputs = {"gate_id": gate_id, "stage": stage, "details": details}
    _ok(await client.patch(f"/api/v1/steps/{step['id']}", json={"status": "waiting", "outputs": outputs}))
    notification = {
        "run_id": run_id,
        "dedupe_key": f"{run_id}:gate:{gate_id}",
        "notification_type": "gate_waiting",
        "title": f"{key} waits for you at gate {gate_id} ({stage})",
        "body": details["summary"],
    }
    _ok(await client.post("/api/v1/notifications", json=notification))


async def move_on(client: httpx.AsyncClient, run_id: str, stage: str) -> None:
    """Start the stage after `stage` in the run's manifest, as its workflow would once a gate is answered."""
    if stage == BESIDE:  # the run never waited on it
        return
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
