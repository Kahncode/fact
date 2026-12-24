"""What the scheduler may start: the mirror's ready tasks filtered by runs, the preview and the active runs."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fact.api.candidates import ready_tasks
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core import generations
from fact.core.factory_project import FACTORY_PROJECT
from fact.core.generations import Generation
from fact.core.scheduler import ReadyTasks
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.version import VERSION
from fastapi import FastAPI, status
from httpx import AsyncClient
from mirror_github import FakeApp, MirrorGitHub
from scheduler_env import POOL, add_run, connect_runner, write_config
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
async def mirrored(app: FastAPI, acme_app: FakeApp) -> None:
    """Mirror acme's issues, as the task sync does."""
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]


async def _ready(app: FastAPI) -> ReadyTasks:
    async with app.state.sessions() as session:
        return await ready_tasks(app.state.settings, session)


async def test_ready_tasks_with_deps_done_and_never_run(app: FastAPI) -> None:
    got = await _ready(app)
    # #1 is done, #7 waits on #6 (listed, held)
    assert [(t.task_id, t.hold) for t in got.tasks] == [("4", None), ("5", None), ("6", None), ("7", "dependency")]
    # remote's home is not served, and broken's config is invalid: neither has a pool; each other project its own
    want = [(f"{FACTORY_PROJECT}/local", 0, 2, [FACTORY_PROJECT]), (POOL, 0, 3, ["acme"])]
    assert [(p.pool, p.active, p.max_concurrent_runs, p.projects) for p in got.pools] == want


async def test_which_tasks_with_runs_are_offered_again(app: FastAPI, client: AsyncClient) -> None:
    await add_run(client, 1, "gh:acme/app#6")  # queued: active
    await add_run(client, 2, "gh:acme/app#4", **FAILED)  # failed: the scheduler retries it
    await add_run(client, 3, "gh:acme/app#5", status="finished", outcome="failed")  # its start never reached Temporal
    got = await _ready(app)
    assert [(t.task_id, t.failed_runs, t.hold) for t in got.tasks] == [  # in start order
        ("4", 1, None),
        ("5", 0, None),
        ("7", 0, "dependency"),
    ]
    assert next(p.active for p in got.projects if p.project == PROJECT) == 1
    assert next(p.active for p in got.pools if p.pool == POOL) == 1
    await add_run(client, 4, "gh:acme/app#5", **{**FAILED, "outcome": "needs_human"})
    # the label such a run end adds holds it, not its history
    assert ("5", 0, None) in [(t.task_id, t.failed_runs, t.hold) for t in (await _ready(app)).tasks]


async def test_the_failure_cap_holds_the_issue_by_its_label(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    for n in range(1, 4):
        await add_run(client, n, "gh:acme/app#4", trigger="scheduler", **FAILED)
    capped = next(t for t in (await _ready(app)).tasks if t.task_id == "4")
    assert (capped.failed_runs, capped.hold) == (3, "needs_human")
    assert "fact:needs-human" in acme_github.issues[4].labels
    preview = (await client.get(PREVIEW)).json()
    held = next(p for p in preview["tasks"] if p["task"]["task_id"] == "4")
    assert held["hold"] == "needs_human"


async def test_runs_an_error_of_their_workflows_code_ended_never_hold_the_task(
    app: FastAPI, client: AsyncClient, acme_github: MirrorGitHub
) -> None:
    end = {"stage": "implement", "attempt": 1, "cause": "code_error"}
    for n in range(1, 4):
        await add_run(client, n, "gh:acme/app#4", trigger="scheduler", **FAILED, end=end)

    task = next(t for t in (await _ready(app)).tasks if t.task_id == "4")

    assert (task.failed_runs, task.hold) == (0, None)
    assert "fact:needs-human" not in acme_github.issues[4].labels


async def test_a_paused_project_keeps_its_tasks_own_hold_for_display(app: FastAPI, client: AsyncClient) -> None:
    for n in range(1, 4):
        await add_run(client, n, "gh:acme/app#4", trigger="scheduler", **FAILED)
    await client.post(f"/api/v1/projects/{PROJECT}/pause")

    capped = next(t for t in (await _ready(app)).tasks if t.task_id == "4")

    assert (capped.hold, capped.task_hold) == ("paused", "needs_human")  # the scheduler reads `hold`


async def test_preview_order_reasons_and_runners(app: FastAPI, client: AsyncClient) -> None:
    await add_run(client, 1, "gh:acme/app#5", trigger="scheduler", **FAILED)
    await connect_runner(app.state, free=3)
    preview = (await client.get(PREVIEW)).json()
    # by number; #7 waits on #6; the cap of 3 for acme holds nothing
    assert [(p["task"]["task_id"], p["hold"]) for p in preview["tasks"]] == [
        ("4", None),
        ("5", None),
        ("6", None),
        ("7", "dependency"),
    ]
    await connect_runner(app.state, free=0)  # every slot it holds is taken
    preview = (await client.get(PREVIEW)).json()
    (runner,) = next(p for p in preview["pools"] if p["pool"] == POOL)["runners"]
    assert (runner["machine_id"], runner["free"]) == ("m1", 0)
    why = f"the runners of pool {POOL} have no free slot"
    assert [(p["hold"], p["detail"]) for p in preview["tasks"][:3]] == [("runners", why)] * 3


async def test_a_paused_projects_tasks_are_held_paused_until_it_is_resumed(client: AsyncClient) -> None:
    await client.post(f"/api/v1/projects/{PROJECT}/pause")

    preview = (await client.get(PREVIEW)).json()
    assert {(p["task"]["project"], p["hold"]) for p in preview["tasks"]} == {(PROJECT, "paused")}
    assert f"project {PROJECT} is paused" in preview["tasks"][0]["detail"]
    assert (await client.get(f"/api/v1/projects/{PROJECT}")).json()["held"] == [
        {"reason": "paused", "detail": f"project {PROJECT} is paused"}
    ]

    await client.post(f"/api/v1/projects/{PROJECT}/resume")
    preview = (await client.get(PREVIEW)).json()
    assert "paused" not in {p["hold"] for p in preview["tasks"]}
    assert (await client.get(f"/api/v1/projects/{PROJECT}")).json()["held"] == []


async def test_a_project_whose_fact_range_excludes_this_version_starts_nothing(
    client: AsyncClient, checkout: Path
) -> None:
    """The range is read from the API's checkout, not the mirror."""
    write(checkout, {".fact/project.yaml": PROJECT_YAML.replace('fact: "~0.29"', 'fact: "~0.0"')})

    preview = (await client.get(PREVIEW)).json()
    assert {p["hold"] for p in preview["tasks"]} == {"incompatible"}
    assert f"this factory runs fact {VERSION}" in preview["tasks"][0]["detail"]
    refused = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#4"})
    assert refused.status_code == status.HTTP_409_CONFLICT
    assert "declares fact '~0.0'" in refused.json()["detail"]


async def test_a_project_a_factory_problem_refuses_is_held_by_the_factory(client: AsyncClient, checkout: Path) -> None:
    """A range only a newer fact satisfies: no change in the project fixes it, so its tasks send the person to Home."""
    write(checkout, {".fact/project.yaml": PROJECT_YAML.replace('fact: "~0.29"', 'fact: ">=99.0"')})

    preview = (await client.get(PREVIEW)).json()
    assert {(p["hold"], p["detail"]) for p in preview["tasks"]} == {("factory", "held by a factory problem: see Home")}
    tasks = (await client.get(f"/api/v1/projects/{PROJECT}/tasks")).json()
    held = [t for t in tasks if t["queue"] == "held" and t["task_hold"] is None]
    assert held
    assert {(t["hold"], t["hold_detail"]) for t in held} == {("factory", "held by a factory problem: see Home")}


async def test_active_runs(client: AsyncClient) -> None:
    await add_run(client, 1, "gh:acme/app#6", status="waiting")  # waiting at a gate: counts
    await add_run(client, 2, "gh:acme/app#4", **FAILED)
    assert (await client.get("/api/v1/scheduler/active")).json() == {"active": 1}


async def test_a_project_the_newest_worker_generation_refused_starts_nothing(app: FastAPI, client: AsyncClient) -> None:
    reason = f"project {PROJECT} declares fact '~0.0' in .fact/project.yaml, but this is fact {VERSION}"
    directory = generations.generations_dir(app.state.settings.data_dir)
    generations.write(directory, Generation("1-aaaaaaaaaaaa", "a" * 40, incompatible={PROJECT: reason}))
    # the API's checkout is compatible, but the worker loaded a default-branch SHA that is not

    preview = (await client.get(PREVIEW)).json()
    assert {p["hold"] for p in preview["tasks"]} == {"incompatible"}
    assert preview["tasks"][0]["detail"] == reason
    refused = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#4"})
    assert refused.status_code == status.HTTP_409_CONFLICT
    assert reason in refused.json()["detail"]
