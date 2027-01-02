"""
The seeded API's project `demo` (`scripts/seeded_api.py`): its home, and its runs and notifications, seeded through the API.

Runs, steps, outputs and notifications go through the API's own routes, so they are stored as the worker would store
them, all of workflow `standard`: a failed run (`run_failed`), a passed one with a PR to review (`prs_ready`), a running
one of `gh:example/demo#2` waiting at a gate (`gate_waiting`), and one whose checks looped. `seed` also seeds the other
modules' parts (`seeded_live`, `seeded_chats`, `seeded_onboarding`, `seeded_history`, `seeded_roles`, `seeded_empty`, ...).
"""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import seeded_empty
import seeded_github
import seeded_roles
from fact.api.app import create_app
from fact.core.local_auth import auth_headers
from fact.core.models import Project
from fact.core.settings import Settings
from fastapi import FastAPI
from seeded_chats import seed_chats
from seeded_filed import seed_filed
from seeded_history import seed_history
from seeded_live import seed_live
from seeded_onboarding import seed_onboarding
from seeded_runners import seed_demo_runners, seed_runners
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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
    {
        "id": "implement",
        "label": "Implement",
        "executor": "agent",
        "description": "Writes the change the task asks for.",
    },
    {
        "id": "checks",
        "label": "Checks",
        "executor": "shell",
        "loops_to": "implement",
        "description": "Runs the repository's checks on the change.",
    },
    {
        "id": "wait_for_review",
        "label": "Wait for review",
        "executor": "gate",
        "description": "Waits for a person to review the PR on GitHub.",
    },
]
# (stage, executor, attempt, start minute, end minute, outcome)
LOOP_STEPS = [
    ("implement", "agent", 1, 0, 12, "passed"),
    ("checks", "shell", 1, 12, 15, "failed_checks"),
    ("implement", "agent", 2, 15, 24, "passed"),
    ("checks", "shell", 2, 24, 27, "passed"),
    ("wait_for_review", "gate", 1, 27, 27 + 2 * 24 * 60, "passed"),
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
  chat: chat
experiments:
  verify_tool:
    description: Give implement a verify tool that runs lint and tests in its session, to cut checks fixes.
    scorers: [code_quality]
    variants:
      tool: {{probability: 0.5}}
benchmarks:
  repetitions: 2
  scorers: [code_quality]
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
    title = f"{GATE_TASK} needs your answer"
    fields = {
        "notification_type": "gate_waiting",
        "title": title,
        "body": GATE_ASKS,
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
    failed = {"notification_type": "run_failed", "title": "task:seed-failed: the run failed", "body": "Checks failed."}
    await _notify(client, runs["seed-failed"], "run_failed", failed)
    change_set = {
        "output_type": "change_set",
        "state": "open",
        "data": {"prs": [{"repo": f"example/{PROJECT}", "number": 7, "url": PR_URL}]},
    }
    await _send(client, "PUT", f"/api/v1/runs/{runs['seed-passed']}/outputs/change_set", change_set)
    body = f"{PR_URL}\n\nWhy a review:\n- touches the API"
    ready = {
        "notification_type": "prs_ready",
        "title": "task:seed-passed: PR #7 is ready for your review",
        "body": body,
        "review_reasons": ["touches the API"],
    }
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
        for create, changes in SAMPLE_RUNS:
            body = {"project": PROJECT, "workflow_type": "standard", **create}
            run = await _send(client, "POST", "/api/v1/run-records", body)
            runs[create["workflow_id"]] = run["id"]
            if changes is not None:
                await _send(client, "PATCH", f"/api/v1/runs/{run['id']}", changes)
        await seed_history(client, app.state.sessions, PROJECT)
        await _seed_loop(client)
        await seed_live(client, app.state.sessions, PROJECT)
        await _seed_notifications(client, runs)
        await seed_filed(client, runs["seed-passed"])
        await seed_chats(client, app.state.sessions, PROJECT)
        await seeded_github.mirror_tasks(app.state.sessions, PROJECT)
        await seed_onboarding(app.state.sessions, app.state.settings)
        await seed_demo_runners(app.state.sessions, PROJECT, runs["seed-running"])
        await seed_runners(app.state.sessions)
        await _send(client, "POST", f"/api/v1/projects/{PROJECT}/pause", {})
        await keep_not_internal(app.state.sessions)
        await seeded_empty.grant_local_user(app.state.sessions, PROJECT)
        await seeded_empty.seed_empty(app.state.sessions)
        await _send(client, "PUT", f"/api/v1/projects/{PROJECT}/visibility", {"visibility": "public"})
        cookies = await seeded_roles.seed_roles(app)
        await seed_runners(app.state.sessions)  # the projects seeded since too
        return cookies


async def keep_not_internal(sessions: async_sessionmaker[AsyncSession]) -> None:
    """
    Make `demo`, `vault` and `empty`, those seeded so far, not internal, as projects registered outside a dev environment.

    The seeded API runs as `fact dev`, where every API start makes every project internal, so never public and open to
    any factory admin (`fact.api.projects.sync_projects`): the public view's and the roles' scenarios need projects that
    are not. No route changes it, so it is set in the database, again after each start (`seeded_temporal.serving_app`).
    """
    names = (PROJECT, seeded_roles.PROJECT, seeded_empty.PROJECT)
    async with sessions() as session:
        await session.execute(update(Project).where(Project.name.in_(names)).values(internal=False))
        await session.commit()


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
