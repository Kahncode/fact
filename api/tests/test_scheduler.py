"""What the scheduler may start: the mirror's ready tasks filtered by runs, the preview and the active runs."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fact.api.candidates import ready_tasks
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.api.usage_gate import ROW_ID
from fact.core import generations
from fact.core.generations import Generation
from fact.core.models import UsageGateAnswer
from fact.core.project_config import DEFAULT_MAX_CONCURRENT_RUNS
from fact.core.scheduler import ReadyTasks
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.usage_gate import GateState, GateWindow, UsageCheck
from fact.core.version import VERSION
from fastapi import FastAPI, status
from httpx import AsyncClient
from scheduler_env import add_run, write_config
from task_repo import PROJECT, PROJECT_YAML, write

PREVIEW = "/api/v1/scheduler/preview"
FAILED = {"status": "finished", "outcome": "failed", "ended_at": "2026-11-26T00:00:00Z"}


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture(autouse=True)
async def mirrored(app: FastAPI) -> None:
    """Mirror acme's file tasks as on origin/main, as the task sync does."""
    await sync_pass(app.state.settings, app.state.sessions, None, Deadline(60))


async def _ready(app: FastAPI) -> ReadyTasks:
    async with app.state.sessions() as session:
        return await ready_tasks(app.state.settings, session)


async def test_ready_tasks_with_deps_done_and_never_run(app: FastAPI) -> None:
    got = await _ready(app)
    # M1-01 is done, M1-03 waits on M1-02 (listed, held), M1-04 is only in the working tree.
    assert sorted((t.task_id, t.depth, t.hold) for t in got.tasks) == [
        ("M1-02", 1, None),
        ("M1-03", 2, "dependency"),
        ("M2-01", 0, None),
        ("M2-02", 0, None),
    ]
    assert {p.project: (p.active, p.max_concurrent_runs) for p in got.projects} == {
        PROJECT: (0, 3),
        "remote": (0, DEFAULT_MAX_CONCURRENT_RUNS),  # no checkout: the default
        "broken": (0, 1),  # its config is read, though it is no git checkout
    }


async def test_which_tasks_with_runs_are_offered_again(app: FastAPI, client: AsyncClient) -> None:
    await add_run(client, 1, "task:M1-02")  # queued: active
    await add_run(client, 2, "task:M2-01", **FAILED)  # failed: the scheduler retries it
    await add_run(client, 3, "task:M2-02", status="finished", outcome="failed")  # its start never reached Temporal
    got = await _ready(app)
    assert [(t.task_id, t.failed_runs, t.hold) for t in got.tasks] == [  # in start order
        ("M2-01", 1, None),
        ("M2-02", 0, None),
        ("M1-03", 0, "dependency"),
    ]
    assert next(p.active for p in got.projects if p.project == PROJECT) == 1
    await add_run(client, 4, "task:M2-02", **{**FAILED, "outcome": "needs_human"})  # a person restarts it
    assert "M2-02" not in [t.task_id for t in (await _ready(app)).tasks]


async def test_failure_cap_and_its_reset_by_a_manual_run(app: FastAPI, client: AsyncClient) -> None:
    for n in range(1, 4):
        await add_run(client, n, "task:M2-01", trigger="scheduler", **FAILED)
    m2_01 = next(t for t in (await _ready(app)).tasks if t.task_id == "M2-01")
    assert (m2_01.failed_runs, m2_01.hold) == (3, "failure_cap")
    preview = (await client.get(PREVIEW)).json()
    held = next(p for p in preview["tasks"] if p["task"]["task_id"] == "M2-01")
    assert held["hold"] == "failure_cap"
    assert "3 failed runs in a row" in held["detail"]
    await add_run(client, 4, "task:M2-01", trigger="manual", **FAILED)  # Run now, failed again
    m2_01 = next(t for t in (await _ready(app)).tasks if t.task_id == "M2-01")
    assert (m2_01.failed_runs, m2_01.hold) == (1, None)


async def test_a_paused_project_keeps_its_tasks_failure_cap_for_display(app: FastAPI, client: AsyncClient) -> None:
    for n in range(1, 4):
        await add_run(client, n, "task:M2-01", trigger="scheduler", **FAILED)
    await client.post(f"/api/v1/projects/{PROJECT}/pause")

    m2_01 = next(t for t in (await _ready(app)).tasks if t.task_id == "M2-01")

    assert (m2_01.hold, m2_01.task_hold) == ("paused", "failure_cap")  # the scheduler reads `hold`


async def test_preview_order_reasons_and_usage(app: FastAPI, client: AsyncClient) -> None:
    await add_run(client, 1, "task:M2-02", trigger="scheduler", **FAILED)
    preview = (await client.get(PREVIEW)).json()
    # M2-01 and M2-02 (depth 0) before M1-02 (depth 1); M1-03 waits on M1-02; the cap of 3 for acme holds nothing
    assert [(p["task"]["task_id"], p["hold"]) for p in preview["tasks"]] == [
        ("M2-01", None),
        ("M2-02", None),
        ("M1-02", None),
        ("M1-03", "dependency"),
    ]
    resets = datetime.now(UTC) + timedelta(hours=2)
    window = GateWindow(name="five_hour", utilization=0.93, reserve=0.1, resets_at=resets, full=True)
    answer = UsageCheck(state=GateState.FULL, windows=[window], reason="five_hour 93%", next_call_at=resets)
    async with app.state.sessions() as session:  # any process's last answer, read as it is: no call to the endpoint
        await session.merge(UsageGateAnswer(id=ROW_ID, answer=answer.model_dump(mode="json"), stalls=0))
        await session.commit()
    preview = (await client.get(PREVIEW)).json()
    assert preview["usage"]["windows"][0]["reserve"] == 0.1  # noqa: PLR2004
    assert [(p["hold"], p["detail"]) for p in preview["tasks"][:3]] == [("usage", "five_hour 93%")] * 3
    (held,) = next(p for p in (await client.get("/api/v1/projects")).json() if p["name"] == PROJECT)["held"]
    assert (held["reason"], datetime.fromisoformat(held["until"])) == ("usage", resets)  # the Home banner


async def test_a_paused_projects_tasks_are_held_paused_until_it_is_resumed(client: AsyncClient) -> None:
    await client.post(f"/api/v1/projects/{PROJECT}/pause")

    preview = (await client.get(PREVIEW)).json()
    assert {(p["task"]["project"], p["hold"]) for p in preview["tasks"]} == {(PROJECT, "paused")}
    assert f"project {PROJECT} is paused" in preview["tasks"][0]["detail"]
    assert (await client.get(f"/api/v1/projects/{PROJECT}")).json()["held"] == [
        {"reason": "paused", "until": None, "detail": f"project {PROJECT} is paused"}
    ]

    await client.post(f"/api/v1/projects/{PROJECT}/resume")
    preview = (await client.get(PREVIEW)).json()
    assert "paused" not in {p["hold"] for p in preview["tasks"]}
    assert (await client.get(f"/api/v1/projects/{PROJECT}")).json()["held"] == []


async def test_a_project_whose_fact_range_excludes_this_version_starts_nothing(
    client: AsyncClient, checkout: Path
) -> None:
    """The range is read from the API's checkout, not the mirror."""
    write(checkout, {".fact/project.yaml": PROJECT_YAML.replace('fact: "~0.5"', 'fact: "~0.0"')})

    preview = (await client.get(PREVIEW)).json()
    assert {p["hold"] for p in preview["tasks"]} == {"incompatible"}
    assert f"this is fact {VERSION}" in preview["tasks"][0]["detail"]
    refused = await client.post("/api/v1/runs/start", json={"task_key": "task:M2-01"})
    assert refused.status_code == status.HTTP_409_CONFLICT
    assert "declares fact '~0.0'" in refused.json()["detail"]


async def test_active_runs(client: AsyncClient) -> None:
    await add_run(client, 1, "task:M1-02", status="waiting")  # paused on the usage limit: counts
    await add_run(client, 2, "task:M2-01", **FAILED)
    assert (await client.get("/api/v1/scheduler/active")).json() == {"active": 1}


async def test_a_project_the_newest_worker_generation_refused_starts_nothing(app: FastAPI, client: AsyncClient) -> None:
    reason = f"project {PROJECT} declares fact '~0.0' in .fact/project.yaml, but this is fact {VERSION}"
    directory = generations.generations_dir(app.state.settings.data_dir)
    generations.write(directory, Generation("1-aaaaaaaaaaaa", "a" * 40, incompatible={PROJECT: reason}))
    # the API's checkout is compatible, but the worker loaded a default-branch SHA that is not

    preview = (await client.get(PREVIEW)).json()
    assert {p["hold"] for p in preview["tasks"]} == {"incompatible"}
    assert preview["tasks"][0]["detail"] == reason
    refused = await client.post("/api/v1/runs/start", json={"task_key": "task:M2-01"})
    assert refused.status_code == status.HTTP_409_CONFLICT
    assert reason in refused.json()["detail"]
