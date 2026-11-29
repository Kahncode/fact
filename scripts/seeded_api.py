"""
Run the API on a temporary database seeded with sample runs, for the web UI's Playwright scenarios.

`uv run python scripts/seeded_api.py --port 8765` (`web/playwright.config.ts` starts it). The data folder is
removed when the server stops. Runs are seeded through the API's own routes, so they are stored as the worker
would store them.
"""

import argparse
import asyncio
import os
import signal
import tempfile
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from fact.api.app import create_app
from fact.core.settings import CONFIG_VAR, Settings, reset_settings

PROJECT = "demo"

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
LOOP_MANIFEST = [
    {"id": "implement", "label": "Implement", "kind": "agent"},
    {"id": "checks", "label": "Checks", "kind": "shell", "loops_to": "implement"},
    {"id": "wait_for_review", "label": "Wait for review", "kind": "github"},
]
# (stage, kind, attempt, start minute, end minute, outcome)
LOOP_STEPS = [
    ("implement", "agent", 1, 0, 12, "passed"),
    ("checks", "shell", 1, 12, 15, "failed_checks"),
    ("implement", "agent", 2, 15, 24, "passed"),
    ("checks", "shell", 2, 24, 27, "passed"),
    ("wait_for_review", "github", 1, 27, 27 + 2 * 24 * 60, "passed"),
]
LOOP_START = datetime(2026, 11, 1, 10, tzinfo=UTC)


def write_config(data_dir: Path, port: int) -> Path:
    config = data_dir / "fact.yaml"
    config.write_text(
        f"data_dir: {(data_dir / 'data').as_posix()}\n"
        f"api:\n  host: 127.0.0.1\n  port: {port}\n"
        f"projects:\n  - name: {PROJECT}\n    home: example/{PROJECT}\n",
        encoding="utf-8",
    )
    return config


async def _send(client: httpx.AsyncClient, method: str, url: str, body: dict[str, Any]) -> dict[str, Any]:
    response = await client.request(method, url, json=body)
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED}:
        msg = f"{method} {url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response.json()


async def seed(settings: Settings) -> None:
    """Create the sample runs through the API in process; the database outlives this app."""
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://seed") as client,
    ):
        for create, update in SAMPLE_RUNS:
            body = {"project": PROJECT, "workflow_type": "task", **create}
            run = await _send(client, "POST", "/api/v1/runs", body)
            if update is not None:
                await _send(client, "PATCH", f"/api/v1/runs/{run['id']}", update)
        await _seed_loop(client)


async def _seed_loop(client: httpx.AsyncClient) -> None:
    run = await _send(client, "POST", "/api/v1/runs", {"project": PROJECT, "workflow_type": "task", **LOOP_RUN})
    at = LOOP_START.isoformat()
    await _send(client, "PATCH", f"/api/v1/runs/{run['id']}", {"manifest": LOOP_MANIFEST, "started_at": at})
    for stage, kind, attempt, start, end, outcome in LOOP_STEPS:
        started = (LOOP_START + timedelta(minutes=start)).isoformat()
        body = {"stage_id": stage, "kind": kind, "attempt": attempt, "started_at": started}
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
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, _exit_on_sigterm)
    with tempfile.TemporaryDirectory(prefix="fact-seeded-api-", ignore_cleanup_errors=True) as tmp:
        os.environ[CONFIG_VAR] = str(write_config(Path(tmp), args.port))
        reset_settings()
        settings = Settings()
        asyncio.run(seed(settings))
        # The server answers /health only once seeding is done, which is what Playwright waits for.
        uvicorn.run(create_app(settings), host="127.0.0.1", port=args.port, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
