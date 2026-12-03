"""
Run the API on a temporary database seeded with sample runs, for the web UI's Playwright scenarios.

The one project, `demo`, is paused, of organization `default` and public (signed out it opens read only, `web/e2e/public.spec.ts`), and has a
local home whose `.fact/` holds its settings and one workflow file. The local sign-in's user is its `admin`, so it is listed.
The private project `vault` has a viewer, a member and an admin, whose session cookies `--roles-file` writes out
(`seeded_roles.py`, `web/e2e/roles.spec.ts`).
The GitHub App is a fake reaching a few more repositories to register (`scripts/seeded_github.py`).

`uv run python scripts/seeded_api.py --port 8765 --token-file <path>` (`web/playwright.config.ts` starts it). The data
folder is removed when the server stops. Auth is on as in `fact dev`: the seeding calls send the local provider's
token, which `--token-file` copies out for the Playwright scenarios to sign in with (`web/e2e/sign-in.setup.ts`). Runs, steps, outputs and notifications are seeded through the API's own routes, so
they are stored as the worker would store them, all of workflow `standard`: a failed run (`run_failed`), a passed one
with a PR to review (`prs_ready`), a running one waiting at a gate (`gate_waiting`), one whose checks looped, and one
running its agent step, whose output a scenario appends to (`seeded_live`), and the onboarding project `widgets`, its
run in `_factory` waiting at `configure` (`seeded_onboarding`), after a history of finished runs over two
workflow versions on past days, for the workflow dashboard (`seeded_history`). The project's tasks are the fake GitHub's
issues of `example/demo`, mirrored at the start. There is no Temporal: a stand-in answers a gate as the run's workflow and worker would
(`SeededTemporal`), ending its step, which resolves its notification, answers the status query with an empty status,
and accepts a start, whose run stays queued (an onboarding run is recorded started at `detect`, a planning run waiting in
its interactive step, whose actions `seeded_planning` takes as the `plan` workflow would).
"""

import argparse
import asyncio
import os
import signal
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import seeded_github
import seeded_planning
import seeded_roles
import uvicorn
from fact.api import organizations
from fact.api.app import create_app
from fact.api.project_access.rows import record
from fact.api.project_access.users import local_user
from fact.core.enums import AccessRole
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.gates import ANSWER_GATE, SEND_MESSAGE, STATUS, GateAnswer, GateDecision, SessionAction, WorkflowStatus
from fact.core.local_auth import auth_headers, ensure_local_token
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI, HTTPException
from seeded_filed import seed_filed
from seeded_history import seed_history
from seeded_live import seed_live
from seeded_onboarding import move_on, record_start, seed_onboarding
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

PROJECT = "demo"
GATE_ID = "needs_human-1"
PR_URL = f"https://github.com/example/{PROJECT}/pull/7"

# Each sample run: its create body, then the update the worker would send, if any.
SAMPLE_RUNS: list[tuple[dict[str, str], dict[str, str] | None]] = [
    ({"workflow_id": "seed-failed", "task_key": "task:seed-failed"}, {"status": "finished", "outcome": "failed"}),
    (
        {"workflow_id": "seed-failed-again", "task_key": "task:seed-failed-again"},
        {"status": "finished", "outcome": "failed"},
    ),
    ({"workflow_id": "seed-passed", "task_key": "task:seed-passed"}, {"status": "finished", "outcome": "succeeded"}),
    ({"workflow_id": "seed-running", "task_key": "task:seed-running"}, {"status": "running"}),
]


# A finished run whose checks failed once, so implement and checks each ran twice (a loop), then waited on a review.
LOOP_RUN = {"workflow_id": "seed-loop", "task_key": "task:seed-loop"}
# what `record_run_started` records: the build id, the fact version, the `.fact/` tree hash and the home commit
LOOP_VERSIONS = {
    "worker_version": "3f2a9c41d0be+8e1d4b7a20c9",
    "fact_version": "0.5.2",
    "config_version": "8e1d4b7a20c95f3e6a1b2c3d4e5f60718293a4b5",  # pragma: allowlist secret (a fake tree hash)
    "home_sha": "c41d0be93f2a7e6d5c4b3a291807f6e5d4c3b2a1",  # pragma: allowlist secret (a fake commit SHA)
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
  default: standard
  plan: plan
"""
WORKFLOW_PY = """from fact.sdk import ChangeSet, Workflow, workflow


@workflow("standard")
class Standard(Workflow):
    ship = ChangeSet(merge_method="rebase")
"""
WORKFLOW_YAML = """serves:
  types: [feature, bug]
stages:
  implement:
    model: opus
    prompt: implement
"""


def write_home(home: Path) -> None:
    """Write the project's home checkout: only the `.fact/` files the Settings page reads."""
    (home / ".fact" / "workflows").mkdir(parents=True)
    (home / ".fact" / "project.yaml").write_text(PROJECT_YAML, encoding="utf-8")
    (home / ".fact" / "workflows" / "standard.yaml").write_text(WORKFLOW_YAML, encoding="utf-8")
    (home / ".fact" / "workflows" / "standard.py").write_text(WORKFLOW_PY, encoding="utf-8")


def write_config(data_dir: Path, port: int) -> Path:
    home = data_dir / "home"
    write_home(home)
    config = data_dir / "fact.yaml"
    config.write_text(
        f"data_dir: {(data_dir / 'data').as_posix()}\n"
        f"api:\n  host: 127.0.0.1\n  port: {port}\n"
        f"projects:\n  - name: {PROJECT}\n    home: example/{PROJECT}\n    path: {home.as_posix()}\n",
        encoding="utf-8",
    )
    return config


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


async def _open_gate(client: httpx.AsyncClient, run_id: str) -> None:
    """Open gate `needs_human-1` as `record_gate_opened` and the workflow's notification would."""
    step = await _send(client, "POST", f"/api/v1/runs/{run_id}/steps", {"stage_id": "needs_human", "executor": "gate"})
    outputs = {"gate_id": GATE_ID, "stage": "needs_human", "details": {"summary": "Approve to go on."}}
    await _send(client, "PATCH", f"/api/v1/steps/{step['id']}", {"status": "waiting", "outputs": outputs})
    await _send(client, "PATCH", f"/api/v1/runs/{run_id}", {"status": "waiting"})
    title = f"task:seed-running waits for you at gate {GATE_ID} (needs_human)"
    fields = {"notification_type": "gate_waiting", "title": title, "body": "Approve to go on."}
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
        await _send(client, "POST", f"/api/v1/projects/{PROJECT}/pause", {})
        await _move_to_default(app.state.sessions)
        await _grant_local_user(app.state.sessions)
        await _send(client, "PUT", f"/api/v1/projects/{PROJECT}/visibility", {"visibility": "public"})
        return await seeded_roles.seed_roles(app)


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


async def _grant_local_user(sessions: async_sessionmaker[AsyncSession]) -> None:
    """
    Make the local sign-in's user `admin` of `demo`, as its GitHub role would.

    The local user is a factory admin, which lists only the projects it has a role on and the internal ones
    (`listed`): without a role, Home, the Inbox, the projects list and search would not show `demo`, now of `default`.
    """
    async with sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        if project is None:
            msg = f"project {PROJECT} is not registered"
            raise RuntimeError(msg)
        now = datetime.now(UTC)
        user = await local_user(session, now)
        await session.flush()
        await record(session, user.id, project.id, AccessRole.ADMIN, now)
        await session.commit()


class _SeededHandle:
    """A run's workflow as the API sees it: answering its open gate ends the gate step as the worker would."""

    def __init__(self, app: FastAPI, workflow_id: str) -> None:
        self._app = app
        self._workflow_id = workflow_id

    async def execute_update(self, name: str, answer: GateAnswer | SessionAction, **_: object) -> None:
        if name == SEND_MESSAGE and isinstance(answer, SessionAction):
            async with _client(self._app) as client:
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

    async def result(self, **_: object) -> None:
        """Wait for the workflow to end (Discard after its cancel): `cancel` has already ended the seeded run."""

    async def query(self, name: str, **_: object) -> WorkflowStatus:
        """Answer the status query a running run's page polls: the seeded runs report nothing beyond their rows."""
        if name != STATUS:
            raise HTTPException(HTTPStatus.NOT_IMPLEMENTED, f"the seeded API has no {name}")
        return WorkflowStatus(session=seeded_planning.status(self._workflow_id))


class _SeededClient:
    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def get_workflow_handle(self, workflow_id: str) -> _SeededHandle:
        return _SeededHandle(self._app, workflow_id)

    async def start_workflow(self, workflow: str, arg: object, *, id: str, **_: object) -> None:  # noqa: A002
        """Accept a start (Run now), as Temporal would: its run stays `queued`, as no worker picks it up."""
        if isinstance(arg, RunInput):
            record_start(lambda: _client(self._app), arg)
            seeded_planning.record_start(lambda: _client(self._app), workflow, id, arg)


class SeededTemporal:
    """Stands in for `TemporalConnection` (`app.state.temporal`): the seeded runs have no workflow to call."""

    address = "seeded"

    def __init__(self, app: FastAPI) -> None:
        self._client = _SeededClient(app)

    async def client(self) -> _SeededClient:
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


def _exit_on_sigterm(_signum: int, _frame: object) -> None:
    # Uvicorn stops on SIGTERM, then raises the signal again: exit through Python so the temporary folder goes.
    raise SystemExit(0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token-file", type=Path, help="write the local provider's token here, to sign in with")
    parser.add_argument("--roles-file", type=Path, help="write the session cookies of `vault`'s viewer, member, admin")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, _exit_on_sigterm)
    with tempfile.TemporaryDirectory(prefix="fact-seeded-api-", ignore_cleanup_errors=True) as tmp:
        os.environ[CONFIG_VAR] = str(write_config(Path(tmp), args.port))
        reset_settings()
        settings = Settings()
        token = ensure_local_token(settings)
        if args.token_file is not None:
            args.token_file.parent.mkdir(parents=True, exist_ok=True)
            args.token_file.write_text(token, encoding="utf-8")
        seeded_github.install(PROJECT_YAML)
        cookies = asyncio.run(seed(settings))
        if args.roles_file is not None:
            seeded_roles.write_roles(args.roles_file, cookies)
        # The server answers /health only once seeding is done, which is what Playwright waits for.
        uvicorn.run(serving_app(settings), host="127.0.0.1", port=args.port, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
