"""
Shared by the benchmark tests: acme with benchmarks on, a runner making config versions current, and runs ended.

acme declares `benchmarks:` with 2 repetitions, scorer `judge` and a daily drift at 03:00; benchmark tasks are written
by hand. A runner makes config versions current through the route-holds release, as `fact.worker.process` does.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

import pytest
from acme_github import DEEP, LATER, NEXT, WAITING
from fact.api.mirror import store
from fact.api.sync.budget import Deadline
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from pass_env import sync_pass
from runner_github_env import runner_headers
from scheduler_env import POOL, FakeTemporal, connect_runner, write_config
from task_repo import PROJECT

URL = f"/api/v1/projects/{PROJECT}/benchmarks"
BASE = "b" * 40
FACT = "0.22.4"
BENCHMARKS = 'benchmarks:\n  repetitions: 2\n  scorers: [judge]\n  drift: "0 3 * * *"\n'
CHAT_WORKFLOW = "workflows:\n  chat: chat\n"  # what a chat on results runs


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    project = acme_home / ".fact" / "project.yaml"
    project.write_text(project.read_text(encoding="utf-8") + BENCHMARKS + CHAT_WORKFLOW, encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home, pool_cap=3)))
    reset_settings()
    yield Settings()
    reset_settings()


async def hold_issues(app: FastAPI, keep: int | None = None) -> None:
    """Hold acme's ready issues (`fact:needs-human`) but `keep`, so no other or only that one waits."""
    async with app.state.sessions() as session:
        for n in (NEXT, LATER, DEEP, WAITING):
            row = await store.find(session, f"gh:acme/app#{n}")
            if row is not None and n != keep:
                row.labels = [*row.labels, "fact:needs-human"]
        await session.commit()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    return app.state.temporal


async def add_tasks(client: AsyncClient, count: int = 2) -> list[str]:
    keys = []
    for n in range(count):
        added = await client.post(URL, json={"title": f"Bench {n}", "base_sha": {"acme/home": BASE}})
        assert added.status_code == HTTPStatus.CREATED, added.text
        keys.append(added.json()["key"])
    return keys


async def make_current(app: FastAPI, client: AsyncClient, config: str) -> None:
    """Make config version `config` current, as a runner does."""
    body = {"build_id": f"factory12345+{config}", "fact_version": FACT}
    released = await client.post(
        f"/api/v1/runner/projects/{PROJECT}/route-holds/release",
        json=body,
        headers=await runner_headers(app, POOL),
    )
    assert released.status_code == HTTPStatus.OK, released.text


def benchmark_runs(temporal: FakeTemporal) -> list[RunInput]:
    return [arg for _, arg in temporal.inputs.values() if isinstance(arg, RunInput) and "/bench-" in arg.task.key]


async def end_run(
    client: AsyncClient, run: RunInput, config: str, *, reached: str | None = None, outcome: str = "succeeded"
) -> None:
    """End the run as its worker records it: started on `config`, exposed to the experiment `reached`, then finished."""
    started = {"status": "running", "started_at": datetime.now(UTC).isoformat()}
    started |= {"config_version": config, "fact_version": FACT}
    assert (await client.patch(f"/api/v1/runs/{run.run_id}", json=started)).status_code == HTTPStatus.OK
    if reached is not None:
        exposed = await client.put(f"/api/v1/runs/{run.run_id}/exposures/{reached}", json={"variant": "any"})
        assert exposed.status_code == HTTPStatus.OK, exposed.text
    ended = {"status": "finished", "outcome": outcome, "ended_at": datetime.now(UTC).isoformat()}
    assert (await client.patch(f"/api/v1/runs/{run.run_id}", json=ended)).status_code == HTTPStatus.OK


async def fill_through(
    client: AsyncClient,
    temporal: FakeTemporal,
    config: str,
    ended: tuple[RunInput, ...] = (),
    *,
    reached: str | None = None,
) -> list[RunInput]:
    """End every benchmark run as it starts (but those `ended`), until none starts; return every one that started."""
    done: list[RunInput] = list(ended)
    while pending := [run for run in benchmark_runs(temporal) if run not in done]:
        for run in pending:
            await end_run(client, run, config, reached=reached)
            done.append(run)
    return done
