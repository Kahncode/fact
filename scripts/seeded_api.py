"""
Run the API on a temporary database seeded with sample runs, for the web UI's Playwright scenarios.

The main project, `demo`, is paused, of organization `default` and public (signed out it opens read only, `web/e2e/public.spec.ts`), and has a
local home whose `.fact/` holds its settings and one workflow file. The local sign-in's user is its `admin`, so it is listed.
The private project `vault` has a viewer, a member and an admin, whose session cookies `--roles-file` writes out
(`seeded_roles.py`, `web/e2e/roles.spec.ts`). The project `empty` is active, of organization `default`, its home
`example/empty` on the fake GitHub, with no task, run or notification, so each of its tabs shows its empty state; the
local sign-in's user is its `admin` (`seeded_empty.py`). `--bare` seeds no project at all: only the factory project `_factory`, which the
API registers itself, for the factory with no projects (`scripts/seeded_factory.py` passes it through; Playwright never does).
The GitHub App is a fake reaching a few more repositories to register (`scripts/seeded_github.py`).

`uv run python scripts/seeded_api.py --port 8765 --token-file <path>`. It seeds a template (`write_template`), then
serves the API on a copy of it, which `POST /seeded/reset` swaps for a fresh one (`SeededServer`). `--write-template
<dir>` seeds a template and exits, and `--template <dir>` serves one instead of seeding: Playwright seeds one per run
(`web/e2e/global-setup.ts`), and each worker starts its own API on it with `--port 0` (the port printed once it answers)
and resets it before every scenario (`web/e2e/fixtures.ts`). The data folder is removed when the server stops. Auth is
on as in `fact dev`: the seeding calls send the local provider's token, which `--token-file` copies out for the
Playwright scenarios to sign in with (`web/e2e/fixtures.ts`). Runs, steps, outputs and notifications are seeded through the API's own routes, so
they are stored as the worker would store them, all of workflow `standard`: a failed run (`run_failed`), a passed one
with a PR to review (`prs_ready`), a running one of `gh:example/demo#2` waiting at a gate (`gate_waiting`), one whose checks looped, and one
running its agent step, whose output a scenario appends to (`seeded_live`), and the onboarding project `widgets`, its
run in `_factory` waiting at `review` (`seeded_onboarding`), after a history of finished runs over two
workflow versions on past days, for the workflow dashboard (`seeded_history`). The project's tasks are the fake GitHub's
issues of `example/demo`, mirrored at the start. There is no Temporal: a stand-in answers a gate as the run's workflow and worker would
(`SeededTemporal`), ending its step, which resolves its notification, answers the status query with an empty status,
and accepts a start, whose run stays queued (an onboarding run is recorded started at `detect`, a planning run waiting in
its interactive step, whose actions `seeded_planning` takes as the `plan` workflow would, and an AI edit's run of
`demo`, whose actions `seeded_edit` takes as the factory's `edit` workflow would).
"""

import argparse
import asyncio
import json
import os
import shutil
import signal
import socket
import sys
import tempfile
import threading
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import seeded_edit
import seeded_empty
import seeded_github
import seeded_onboarding
import seeded_planning
import seeded_roles
import uvicorn
from fact.api import organizations
from fact.api.app import create_app
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.gates import ANSWER_GATE, SEND_MESSAGE, STATUS, GateAnswer, GateDecision, SessionAction, WorkflowStatus
from fact.core.hooks import HOOK_WORKFLOW, ROUTE, HookInput, HookOutput, TaskInfo
from fact.core.local_auth import TOKEN_FILE as LOCAL_TOKEN
from fact.core.local_auth import auth_headers, ensure_local_token
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI, HTTPException
from seeded_filed import seed_filed
from seeded_history import seed_history
from seeded_live import seed_live
from seeded_onboarding import move_on, record_start, seed_onboarding
from seeded_runners import seed_demo_runners, seed_runners
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.types import Receive, Scope, Send

PROJECT = "demo"
GATE_ID = "needs_human-1"
PR_URL = f"https://github.com/example/{PROJECT}/pull/7"
GATE_TASK = f"gh:example/{PROJECT}#2"

# Each sample run: its create body, then the update the worker would send, if any.
SAMPLE_RUNS: list[tuple[dict[str, str], dict[str, str] | None]] = [
    ({"workflow_id": "seed-failed", "task_key": "task:seed-failed"}, {"status": "finished", "outcome": "failed"}),
    (
        {"workflow_id": "seed-failed-again", "task_key": "task:seed-failed-again"},
        {"status": "finished", "outcome": "failed"},
    ),
    ({"workflow_id": "seed-passed", "task_key": "task:seed-passed"}, {"status": "finished", "outcome": "succeeded"}),
    # the run waiting at the gate is of a real task, the fake GitHub's #2, held for a person: the inbox pane reads it
    ({"workflow_id": "seed-running", "task_key": GATE_TASK}, {"status": "running"}),
]


# A finished run whose checks failed once, so implement and checks each ran twice (a loop), then waited on a review.
LOOP_RUN = {"workflow_id": "seed-loop", "task_key": "task:seed-loop"}
# what `record_run_started` records: the build id, the fact version, the `.fact/` tree hash and the home commit
LOOP_VERSIONS = {
    "worker_version": "3f2a9c41d0be+8e1d4b7a20c9",
    "fact_version": "0.5.2",
    "config_version": "8e1d4b7a20c95f3e6a1b2c3d4e5f60718293a4b5",  # a fake tree hash
    "home_sha": "c41d0be93f2a7e6d5c4b3a291807f6e5d4c3b2a1",  # a fake commit SHA
}
LOOP_MANIFEST = [
    {"id": "implement", "label": "Implement", "executor": "agent"},
    {"id": "checks", "label": "Checks", "executor": "shell", "loops_to": "implement"},
    {"id": "wait_for_review", "label": "Wait for review", "executor": "github"},
]
# (stage, executor, attempt, start minute, end minute, outcome)
LOOP_STEPS = [
    ("implement", "agent", 1, 0, 12, "passed"),
    ("checks", "shell", 1, 12, 15, "failed_checks"),
    ("implement", "agent", 2, 15, 24, "passed"),
    ("checks", "shell", 2, 24, 27, "passed"),
    ("wait_for_review", "github", 1, 27, 27 + 2 * 24 * 60, "passed"),
]
LOOP_START = datetime(2026, 11, 1, 10, tzinfo=UTC)


PROJECT_YAML = f"""name: {PROJECT}
fact: ">=0.0.0"
repositories:
  - full_name: example/{PROJECT}
    role: app
task_source:
  type: github
  repo: example/{PROJECT}
workflows:
  plan: plan
"""
WORKFLOW_PY = """from fact.sdk import ChangeSet, Workflow, workflow


@workflow("standard")
class Standard(Workflow):
    ship = ChangeSet(merge_method="rebase")
"""
WORKFLOW_YAML = """stages:
  implement:
    prompt: implement
"""


def write_home(home: Path) -> None:
    """Write the project's home checkout: only the `.fact/` files the Settings page reads."""
    (home / ".fact" / "workflows").mkdir(parents=True)
    (home / ".fact" / "project.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    (home / ".fact" / "workflows" / "standard.yaml").write_text(WORKFLOW_YAML, encoding="utf-8")
    (home / ".fact" / "workflows" / "standard.py").write_text(WORKFLOW_PY, encoding="utf-8")


def write_config(config: Path, data_dir: Path, port: int, home: Path | None) -> None:
    """Write the factory's settings at `config`: `demo` its one configured project, its checkout at `home`, else none."""
    text = f"data_dir: {data_dir.as_posix()}\napi:\n  host: 127.0.0.1\n  port: {port}\n"
    if home is not None:
        text += f"projects:\n  - name: {PROJECT}\n    home: example/{PROJECT}\n    path: {home.as_posix()}\n"
    config.write_text(text, encoding="utf-8")


def use_config(config: Path) -> Settings:
    """Make `config` the process's settings (some code reads `get_settings()`), and return them."""
    os.environ[CONFIG_VAR] = str(config)
    reset_settings()
    return Settings()


def _client(app: FastAPI) -> httpx.AsyncClient:
    """Return a client of `app` in process, with the local provider's token, as the worker calls."""
    headers = auth_headers(app.state.settings)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://seed", headers=headers)


async def _send(client: httpx.AsyncClient, method: str, url: str, body: dict[str, Any]) -> Any:  # noqa: ANN401
    response = await client.request(method, url, json=body)
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED}:
        msg = f"{method} {url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response.json()


async def _notify(client: httpx.AsyncClient, run_id: str, key: str, fields: dict[str, str]) -> None:
    """Notify as the workflow's `notify` would: `fields` are the notification type, title and body, the key is per run."""
    notification = {"run_id": run_id, "dedupe_key": f"{run_id}:{key}", **fields}
    await _send(client, "POST", "/api/v1/notifications", notification)


GATE_QUESTION = "Which settings should the form show first?"
GATE_ASKS = f"implement asks: {GATE_QUESTION}"


async def _open_gate(client: httpx.AsyncClient, run_id: str) -> None:
    """Open gate `needs_human-1`, an agent's question, as `record_gate_opened` and the workflow's notification would."""
    step = await _send(client, "POST", f"/api/v1/runs/{run_id}/steps", {"stage_id": "needs_human", "executor": "gate"})
    details = {"summary": GATE_ASKS, "human_need": "instruction", "question": GATE_QUESTION, "stage": "implement"}
    outputs = {"gate_id": GATE_ID, "stage": "needs_human", "details": details}
    await _send(client, "PATCH", f"/api/v1/steps/{step['id']}", {"status": "waiting", "outputs": outputs})
    await _send(client, "PATCH", f"/api/v1/runs/{run_id}", {"status": "waiting"})
    title = f"{GATE_TASK} waits for you at gate {GATE_ID} (needs_human)"
    fields = {
        "notification_type": "gate_waiting",
        "title": title,
        "body": f"{GATE_ASKS}\n\nApprove or reject it in the inbox.",
    }
    await _notify(client, run_id, f"gate:{GATE_ID}", fields)


# a task a run nobody watched filed (`task_filed`): the fake GitHub's planned issue, which no scenario triages
FILED_TASK = f"gh:example/{PROJECT}#3"
FILED = {
    "notification_type": "task_filed",
    "title": "Pick a form library",
    "body": "Compare two.",
    "task_key": FILED_TASK,
    "link": f"/projects/{PROJECT}/tasks/gh%3Aexample%2F{PROJECT}%233",
}


async def _seed_notifications(client: httpx.AsyncClient, runs: dict[str, str]) -> None:
    failed = {"notification_type": "run_failed", "title": "task:seed-failed failed", "body": "Checks failed."}
    await _notify(client, runs["seed-failed"], "run_failed", failed)
    change_set = {
        "output_type": "change_set",
        "state": "open",
        "data": {"prs": [{"repo": f"example/{PROJECT}", "number": 7, "url": PR_URL}]},
    }
    await _send(client, "PUT", f"/api/v1/runs/{runs['seed-passed']}/outputs/change_set", change_set)
    body = f"{PR_URL}\n\nWhy a review:\n- touches the API"
    ready = {"notification_type": "prs_ready", "title": "task:seed-passed: 1 PR ready for review", "body": body}
    await _notify(client, runs["seed-passed"], "prs_ready", ready)
    await _notify(client, runs["seed-failed-again"], f"task_filed:{FILED_TASK}", FILED)
    await _open_gate(client, runs["seed-running"])


async def seed(settings: Settings) -> dict[str, str]:
    """
    Create the sample runs and their notifications, then pause the project and make it public, through the API in process.

    Return the session cookies of the private project's people, by role (`seeded_roles`).

    The database outlives this app.
    """
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        _client(app) as client,
    ):
        runs: dict[str, str] = {}
        for create, update in SAMPLE_RUNS:
            body = {"project": PROJECT, "workflow_type": "standard", **create}
            run = await _send(client, "POST", "/api/v1/run-records", body)
            runs[create["workflow_id"]] = run["id"]
            if update is not None:
                await _send(client, "PATCH", f"/api/v1/runs/{run['id']}", update)
        await seed_history(client, app.state.sessions, PROJECT)
        await _seed_loop(client)
        await seed_live(client, PROJECT)
        await _seed_notifications(client, runs)
        await seed_filed(client, runs["seed-passed"])
        await seeded_github.mirror_tasks(app.state.sessions, PROJECT)
        await seed_onboarding(client, app.state.sessions, app.state.settings)
        await seed_demo_runners(app.state.sessions, PROJECT, runs["seed-running"])
        await seed_runners(app.state.sessions)
        await _send(client, "POST", f"/api/v1/projects/{PROJECT}/pause", {})
        await _move_to_default(app.state.sessions)
        await seeded_empty.grant_local_user(app.state.sessions, PROJECT)
        await seeded_empty.seed_empty(app.state.sessions)
        await _send(client, "PUT", f"/api/v1/projects/{PROJECT}/visibility", {"visibility": "public"})
        cookies = await seeded_roles.seed_roles(app)
        await seed_runners(app.state.sessions)  # the projects seeded since too
        return cookies


async def _move_to_default(sessions: async_sessionmaker[AsyncSession]) -> None:
    """
    Move `demo` to organization `default`, as a project registered outside a dev environment is.

    The seeded API runs as `fact dev`, where every project is `_factory`'s, internal and never public; the public view's
    scenarios need a project of `default`. No organization API exists, so it is set in the database.
    """
    async with sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        if project is None:
            msg = f"project {PROJECT} is not registered"
            raise RuntimeError(msg)
        project.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
        await session.commit()


class _SeededHandle:
    """A run's workflow as the API sees it: answering its open gate ends the gate step as the worker would."""

    def __init__(self, app: FastAPI, workflow_id: str) -> None:
        self._app = app
        self._workflow_id = workflow_id

    async def execute_update(self, name: str, answer: GateAnswer | SessionAction, **_: object) -> None:
        if name == SEND_MESSAGE and isinstance(answer, SessionAction):
            async with _client(self._app) as client:
                if seeded_edit.owns(self._workflow_id):
                    await seeded_edit.act(client, self._workflow_id, answer)
                else:
                    await seeded_planning.act(client, self._workflow_id, answer)
            return
        if name != ANSWER_GATE or not isinstance(answer, GateAnswer):
            raise HTTPException(HTTPStatus.NOT_IMPLEMENTED, f"the seeded API has no {name}")
        async with _client(self._app) as client:
            runs = await _send(client, "GET", f"/api/v1/runs?workflow_id={self._workflow_id}", {})
            run_id = runs[0]["id"]
            steps = (await _send(client, "GET", f"/api/v1/runs/{run_id}", {}))["steps"]
            step = next((s for s in steps if (s["outputs"] or {}).get("gate_id") == answer.gate_id), None)
            if step is None or step["status"] != "waiting":
                raise HTTPException(HTTPStatus.CONFLICT, f"gate {answer.gate_id!r} is not open")
            outcome = "passed" if answer.decision == GateDecision.APPROVE else "needs_human"
            outputs = {**step["outputs"], "decision": answer.decision, "note": answer.note}
            update = {"status": "finished", "outcome": outcome, "outputs": outputs}
            await _send(client, "PATCH", f"/api/v1/steps/{step['id']}", update)
            await _send(client, "PATCH", f"/api/v1/runs/{run_id}", {"status": "running"})
            if answer.decision == GateDecision.APPROVE:
                await move_on(client, run_id, step["stage_id"])

    async def cancel(self, **_: object) -> None:
        """Cancel the run's workflow (Abandon): a planning session ends `stopped`, as the `plan` workflow would."""
        async with _client(self._app) as client:
            await seeded_planning.cancel(client, self._workflow_id)
            await seeded_edit.cancel(client, self._workflow_id)

    async def result(self, **_: object) -> None:
        """Wait for the workflow to end (Discard after its cancel): `cancel` has already ended the seeded run."""

    async def query(self, name: str, **_: object) -> WorkflowStatus:
        """Answer the status query a running run's page polls: the seeded runs report nothing beyond their rows."""
        if name != STATUS:
            raise HTTPException(HTTPStatus.NOT_IMPLEMENTED, f"the seeded API has no {name}")
        session = seeded_edit.status(self._workflow_id) or seeded_planning.status(self._workflow_id)
        return WorkflowStatus(session=session)


SEEDED_BUILD = "seeded+config"  # the build id the seeded projects' `route` answers with


class _SeededClient:
    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def get_workflow_handle(self, workflow_id: str) -> _SeededHandle:
        return _SeededHandle(self._app, workflow_id)

    async def execute_workflow(self, workflow: str, arg: HookInput, **_: object) -> HookOutput:
        """Answer `fact.hook` as the `route` hooks would: an onboarding task runs `onboard`, any other `standard`."""
        if workflow != HOOK_WORKFLOW or arg.hook != ROUTE:
            raise HTTPException(HTTPStatus.NOT_IMPLEMENTED, f"the seeded API runs no {workflow}")
        task = TaskInfo.model_validate_json(arg.input)
        chosen = "onboard" if task.type == "onboard" else "standard"
        return HookOutput(result=json.dumps(chosen), build_id=SEEDED_BUILD)

    async def start_workflow(self, workflow: str, arg: object, *, id: str, **_: object) -> None:  # noqa: A002
        """Accept a start (Run now), as Temporal would: its run stays `queued`, as no worker picks it up."""
        if isinstance(arg, RunInput):
            record_start(lambda: _client(self._app), arg)
            seeded_planning.record_start(lambda: _client(self._app), workflow, id, arg)
            seeded_edit.record_start(lambda: _client(self._app), workflow, id, arg, f"example/{PROJECT}")


class SeededTemporal:
    """Stands in for `TemporalConnection` (`app.state.temporal`): the seeded runs have no workflow to call."""

    address = "seeded"

    def __init__(self, app: FastAPI) -> None:
        self._client = _SeededClient(app)

    async def client(self, namespace: str | None = None) -> _SeededClient:  # noqa: ARG002 - every namespace alike
        return self._client


def serving_app(settings: Settings) -> FastAPI:
    """Return the API with `SeededTemporal` in place of Temporal once its lifespan has started."""
    app = create_app(settings)
    lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def seeded_lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with lifespan(app):
            app.state.temporal = SeededTemporal(app)
            yield

    app.router.lifespan_context = seeded_lifespan
    return app


async def _seed_loop(client: httpx.AsyncClient) -> None:
    run = await _send(
        client, "POST", "/api/v1/run-records", {"project": PROJECT, "workflow_type": "standard", **LOOP_RUN}
    )
    at = LOOP_START.isoformat()
    await _send(
        client, "PATCH", f"/api/v1/runs/{run['id']}", {"manifest": LOOP_MANIFEST, "started_at": at, **LOOP_VERSIONS}
    )
    for stage, executor, attempt, start, end, outcome in LOOP_STEPS:
        started = (LOOP_START + timedelta(minutes=start)).isoformat()
        body = {"stage_id": stage, "executor": executor, "attempt": attempt, "started_at": started}
        step = await _send(client, "POST", f"/api/v1/runs/{run['id']}/steps", body)
        ended = (LOOP_START + timedelta(minutes=end)).isoformat()
        done = {"status": "finished", "outcome": outcome, "ended_at": ended}
        await _send(client, "PATCH", f"/api/v1/steps/{step['id']}", done)
    ended = (LOOP_START + timedelta(minutes=LOOP_STEPS[-1][4])).isoformat()
    finished = {"status": "finished", "outcome": "succeeded", "ended_at": ended}
    await _send(client, "PATCH", f"/api/v1/runs/{run['id']}", finished)


# The template a seeded API copies (`write_template`): the data folder, the home checkout and the roles' cookies.
TEMPLATE_DATA = "data"
TEMPLATE_HOME = "home"
TEMPLATE_ROLES = "roles.json"
# The seeded API's own route, outside the API's: put the API back to the template (`SeededServer.reset`).
RESET_PATH = "/seeded/reset"
# A request still running when a reset starts has this long to end (a stream is not waited for: its client is gone).
RESET_DRAIN = 10.0
STREAM_PATH = "/api/v1/stream"


def write_template(template: Path, *, bare: bool = False) -> None:
    """Seed the template a seeded API starts from and resets to: its data folder, `demo`'s home and the roles' cookies."""
    home = None if bare else template / TEMPLATE_HOME
    if home is not None:
        write_home(home)
    config = template / "fact.yaml"
    write_config(config, template / TEMPLATE_DATA, 0, home)
    settings = use_config(config)
    ensure_local_token(settings)
    seeded_github.install(PROJECT_YAML)
    cookies = {} if bare else asyncio.run(seed(settings))
    seeded_roles.write_roles(template / TEMPLATE_ROLES, cookies)
    config.unlink()


class SeededServer:
    """
    The ASGI app the seeded API serves: the API on a copy of the template's data folder.

    `POST /seeded/reset` puts it back to the template, for each Playwright scenario (`web/e2e/fixtures.ts`): it waits for
    the requests still running, stops the stand-ins acting in the background (a start being recorded, a planning
    session), stops the API, then starts a new one, its stand-ins new, on a fresh copy in a new data folder. Each copy
    gets its own folder, so no file an old connection may still hold is replaced. The home checkout is the template's,
    which nothing writes. The token and the session cookies stay valid: the copy keeps the local token that signs them.
    """

    def __init__(self, template: Path, folder: Path, port: int) -> None:
        self._template = template
        self._folder = folder
        self._port = port
        self._generation = 0
        self._app: FastAPI | None = None
        self._lifespan: AbstractAsyncContextManager[None] | None = None
        self._ready = asyncio.Event()
        self._running = 0  # requests running now, streams left out
        self._idle = asyncio.Event()
        self._idle.set()
        self._lock = asyncio.Lock()

    @property
    def data_dir(self) -> Path:
        return self._folder / f"{TEMPLATE_DATA}-{self._generation}"

    async def start(self) -> None:
        """Start the API on a new copy of the template's data folder."""
        self._generation += 1
        await asyncio.to_thread(shutil.copytree, self._template / TEMPLATE_DATA, self.data_dir)
        home = self._template / TEMPLATE_HOME
        config = self._folder / f"fact-{self._generation}.yaml"
        write_config(config, self.data_dir, self._port, home if home.is_dir() else None)
        settings = use_config(config)
        seeded_github.install(PROJECT_YAML)  # the fake GitHub's issues as seeded
        app = serving_app(settings)
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        self._app, self._lifespan = app, lifespan
        self._ready.set()

    async def stop(self) -> None:
        """Stop the stand-ins acting in the background, then the API."""
        self._ready.clear()
        await seeded_onboarding.stop()
        await seeded_planning.stop()
        seeded_edit.stop()
        if self._lifespan is not None:
            await self._lifespan.__aexit__(None, None, None)
        self._app, self._lifespan = None, None

    async def reset(self) -> None:
        """Put the API back to the template, once the requests still running have ended."""
        async with self._lock:
            self._ready.clear()
            try:
                await asyncio.wait_for(self._idle.wait(), RESET_DRAIN)
            except TimeoutError:
                msg = f"{self._running} requests still running after {RESET_DRAIN} s"
                raise RuntimeError(msg) from None
            old = self.data_dir
            await self.stop()
            await self.start()
            # an old stream may still hold a file of it: what stays goes with the temporary folder
            await asyncio.to_thread(shutil.rmtree, old, ignore_errors=True)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._serve_lifespan(receive, send)
            return
        if scope["type"] == "http" and scope["path"] == RESET_PATH and scope["method"] == "POST":
            await self.reset()
            await send({"type": "http.response.start", "status": HTTPStatus.NO_CONTENT, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await self._ready.wait()
        app = self._app
        if app is None:  # stopped while this request waited
            msg = "the seeded API has stopped"
            raise RuntimeError(msg)
        if scope["type"] != "http" or scope["path"] == STREAM_PATH:
            await app(scope, receive, send)
            return
        self._running += 1
        self._idle.clear()
        try:
            await app(scope, receive, send)
        finally:
            self._running -= 1
            if self._running == 0:
                self._idle.set()

    async def _serve_lifespan(self, receive: Receive, send: Send) -> None:
        await receive()  # lifespan.startup
        try:
            await self.start()
        except Exception as exc:
            await send({"type": "lifespan.startup.failed", "message": repr(exc)})
            raise
        await send({"type": "lifespan.startup.complete"})
        # what `web/e2e/fixtures.ts` waits for: the socket listens already, so a request queues until uvicorn accepts it
        print(f"{READY} http://127.0.0.1:{self._port}", flush=True)
        await receive()  # lifespan.shutdown
        await self.stop()
        await send({"type": "lifespan.shutdown.complete"})


READY = "seeded API listening on"


def _listen(port: int) -> socket.socket:
    """Bind and listen on `port` (0: one the OS picks, read back from the socket)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name != "nt":  # as uvicorn binds: restarting on a fixed port does not wait for TIME_WAIT
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(2048)
    return sock


def _exit_on_sigterm(_signum: int, _frame: object) -> None:
    # Uvicorn stops on SIGTERM, then raises the signal again: exit through Python so the temporary folder goes.
    raise SystemExit(0)


def _stop_when_stdin_closes() -> None:
    """Stop as on SIGTERM once stdin closes: the process that started this one ended it, or ended itself."""
    sys.stdin.buffer.read()
    signal.raise_signal(signal.SIGTERM)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--port", type=int, default=8765, help="0: a free port, printed once the API answers")
    parser.add_argument("--token-file", type=Path, help="write the local provider's token here, to sign in with")
    parser.add_argument("--roles-file", type=Path, help="write the session cookies of `vault`'s viewer, member, admin")
    parser.add_argument("--bare", action="store_true", help="seed no project: only `_factory`, which the API registers")
    parser.add_argument("--template", type=Path, help="start from this template (`--write-template`), not a new seed")
    parser.add_argument("--write-template", type=Path, help="seed a template into this new folder, then exit")
    parser.add_argument("--stop-on-stdin-close", action="store_true", help="stop once stdin closes")
    args = parser.parse_args()
    if args.write_template is not None:
        args.write_template.mkdir(parents=True)
        write_template(args.write_template, bare=args.bare)
        return
    signal.signal(signal.SIGTERM, _exit_on_sigterm)
    if hasattr(signal, "SIGBREAK"):  # Windows: CTRL_BREAK, how `seeded_factory.py` stops it
        signal.signal(signal.SIGBREAK, _exit_on_sigterm)
    if args.stop_on_stdin_close:
        threading.Thread(target=_stop_when_stdin_closes, daemon=True).start()
    with tempfile.TemporaryDirectory(prefix="fact-seeded-api-", ignore_cleanup_errors=True) as tmp:
        template = args.template
        if template is None:
            template = Path(tmp) / "template"
            template.mkdir()
            write_template(template, bare=args.bare)
        if args.token_file is not None:
            token = (template / TEMPLATE_DATA / LOCAL_TOKEN).read_text(encoding="utf-8")
            args.token_file.parent.mkdir(parents=True, exist_ok=True)
            args.token_file.write_text(token, encoding="utf-8")
        if args.roles_file is not None:
            args.roles_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(template / TEMPLATE_ROLES, args.roles_file)
        sock = _listen(args.port)
        server = SeededServer(template, Path(tmp), sock.getsockname()[1])
        config = uvicorn.Config(server, lifespan="on", log_config=None, access_log=False)
        # The server answers once its API has started on the seeded copy, which is what Playwright waits for.
        uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    main()
