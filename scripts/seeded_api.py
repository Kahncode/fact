"""
Run the API on a temporary database seeded with sample runs, for the web UI's Playwright scenarios.

The one project, `demo`, is paused and has a local home whose `.fact/` holds its settings and one workflow file.
The GitHub App is a fake reaching a few more repositories to register (`scripts/seeded_github.py`).

`uv run python scripts/seeded_api.py --port 8765` (`web/playwright.config.ts` starts it). The data folder is
removed when the server stops. Runs are seeded through the API's own routes, so they are stored as the worker
would store them.
"""

import argparse
import asyncio
import os
import signal
import tempfile
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import seeded_github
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


PROJECT_YAML = f"""name: {PROJECT}
fact: ">=0.0.0"
repositories:
  - full_name: example/{PROJECT}
    role: app
task_source:
  kind: github
  repo: example/{PROJECT}
workflows:
  default: standard
merge_method: rebase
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


async def _send(client: httpx.AsyncClient, method: str, url: str, body: dict[str, Any]) -> dict[str, Any]:
    response = await client.request(method, url, json=body)
    if response.status_code not in {HTTPStatus.OK, HTTPStatus.CREATED}:
        msg = f"{method} {url} answered {response.status_code}: {response.text}"
        raise RuntimeError(msg)
    return response.json()


async def seed(settings: Settings) -> None:
    """Create the sample runs and pause the project through the API in process; the database outlives this app."""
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
        await _send(client, "POST", f"/api/v1/projects/{PROJECT}/pause", {})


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
        seeded_github.install(PROJECT_YAML)
        asyncio.run(seed(settings))
        # The server answers /health only once seeding is done, which is what Playwright waits for.
        uvicorn.run(create_app(settings), host="127.0.0.1", port=args.port, log_config=None, access_log=False)


if __name__ == "__main__":
    main()
