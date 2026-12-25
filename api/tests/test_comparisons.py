"""
Comparisons (`fact.api.comparison_steps`, `comparison_runs`, `comparison_stop`): what they run, count and leave alone.

A version is made current before the benchmark tasks are added, so no fill runs but where a test asks for one. acme's
`rare` is compared, whose variant `on` no run gets by chance; a run that ends says whether it reached it (`end_run`).
"""

# ruff: noqa: F811 - the tests take the fixtures imported from benchmark_env by name

from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from acme_github import NEXT
from benchmark_env import (
    URL,
    add_tasks,
    benchmark_runs,
    end_run,
    fill_through,
    hold_issues,
    make_current,
    settings,  # noqa: F401 - fixture
    temporal,  # noqa: F401 - fixture
)
from fact.core.models import Project
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import FakeTemporal
from sqlalchemy import update
from task_repo import PROJECT

COMPARISONS = f"/api/v1/projects/{PROJECT}/comparisons"
PREVIEW = f"/api/v1/projects/{PROJECT}/comparison-preview"
RARE = "rare"


async def _ready(app: FastAPI, client: AsyncClient, tasks: int = 1) -> list[str]:
    await hold_issues(app)
    await make_current(app, client, "cfg-1")
    return await add_tasks(client, tasks)


def _ask(*tasks: str, each: int = 2) -> dict[str, Any]:
    return {"experiment": RARE, "variants": ["on"], "tasks": list(tasks), "runs_each": each}


async def _start(client: AsyncClient, *tasks: str, each: int = 2) -> int:
    started = await client.post(COMPARISONS, json=_ask(*tasks, each=each))
    assert started.status_code == HTTPStatus.CREATED, started.text
    return started.json()["id"]


async def _read(client: AsyncClient, comparison_id: int) -> dict[str, Any]:
    return (await client.get(f"{COMPARISONS}/{comparison_id}")).json()


def _going(temporal: FakeTemporal, *ended: RunInput) -> list[RunInput]:
    return [run for run in benchmark_runs(temporal) if run not in ended]


def _arms(runs: list[RunInput]) -> list[str]:
    """Each run's variant of `rare`; a benchmark run is given no other experiment's (`always` gives a live run "on")."""
    assert all(run.experiments.keys() <= {RARE} for run in runs)
    return [run.experiments[RARE].variant if RARE in run.experiments else "default" for run in runs]


def _counts(read: dict[str, Any]) -> dict[str, tuple[int, int]]:
    return {arm["variant"]: (arm["ended"], arm["succeeded"]) for arm in read["results"]}


async def test_a_comparison_counts_the_runs_done_and_runs_only_what_it_misses_on_its_task_alone(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    key, other = await _ready(app, client, 2)
    assert (await client.post(f"{URL}/run", json={"task_key": key})).status_code == HTTPStatus.OK
    done = await fill_through(client, temporal, "cfg-1", reached=RARE)  # the timeline's 2 runs of the default

    preview = (await client.get(PREVIEW, params=_ask(key, each=3))).json()
    comparison_id = await _start(client, key, each=3)
    started = await _read(client, comparison_id)
    runs = (await fill_through(client, temporal, "cfg-1", tuple(done), reached=RARE))[len(done) :]

    assert (preview["runs"], preview["runs_ended"], preview["runs_left"]) == (6, 2, 4)
    assert (started["state"], started["runs"], started["runs_ended"]) == ("running", 6, 2)
    assert {run.task.key for run in runs} == {key}  # nothing on `other`
    assert _arms(runs) == ["on", "on", "on", "default"]  # the one with the fewest runs next
    finished = await _read(client, comparison_id)
    assert (finished["state"], finished["runs_ended"], _counts(finished)) == (
        "finished",
        6,
        {"on": (3, 3), "default": (3, 3)},
    )
    ran = (await client.get(f"{COMPARISONS}/{comparison_id}/runs")).json()
    assert sorted(run["id"] for run in ran if run["before"]) == sorted(run.run_id for run in done)
    listed = await client.get(COMPARISONS)
    assert [(row["id"], row["state"], row["tasks"]) for row in listed.json()] == [(comparison_id, "finished", [key])]
    assert (await client.get(f"{URL}/tasks/{other}/points")).json() == []


async def test_comparisons_of_the_same_task_and_variant_share_their_runs(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await _ready(app, client)
    first, second = await _start(client, key), await _start(client, key)

    runs = await fill_through(client, temporal, "cfg-1", reached=RARE)

    assert _arms(runs) == ["on", "default", "on", "default"]
    for comparison_id in (first, second, await _start(client, key)):  # a third misses nothing: finished at once
        read = await _read(client, comparison_id)
        assert (read["state"], read["runs_ended"], read["runs"]) == ("finished", 4, 4)
    assert len(benchmark_runs(temporal)) == len(runs)


async def test_a_comparison_goes_on_through_a_new_version_its_variants_in_turn(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await _ready(app, client)
    comparison_id = await _start(client, key)
    [first] = _going(temporal)
    await make_current(app, client, "cfg-2")  # the timeline's fill of cfg-2 opens
    await end_run(client, first, "cfg-1", reached=RARE)

    runs = await fill_through(client, temporal, "cfg-2", (first,), reached=RARE)

    assert _arms(runs) == ["on", "default", "on", "default"]  # its default's runs filled cfg-2's point too
    listed = (await client.get(f"{COMPARISONS}/{comparison_id}/runs")).json()
    assert [run["config_version"] for run in listed] == ["cfg-2", "cfg-2", "cfg-2", "cfg-1"]  # newest first
    assert (await _read(client, comparison_id))["state"] == "finished"
    points = (await client.get(f"{URL}/tasks/{key}/points")).json()
    assert [(point["config_version"], point["runs"]) for point in points] == [("cfg-2", 2)]  # no forced variant's


async def test_a_task_only_a_comparison_runs_is_in_no_fill_and_says_what_uses_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    compared, filled = await _ready(app, client, 2)
    comparison_id = await _start(client, compared)
    assert (await client.get(f"{URL}/fill")).json() is None

    assert (await client.post(f"{URL}/run", json={"task_key": filled})).status_code == HTTPStatus.OK

    fill = (await client.get(f"{URL}/fill")).json()
    assert (fill["tasks"], fill["runs_ended"], fill["runs"]) == (1, 0, 2)
    rows = {row["key"]: row for row in (await client.get(URL)).json()}
    assert rows[compared]["comparisons"] == [{"id": comparison_id, "experiment": RARE}]
    assert rows[filled]["comparisons"] == []
    assert rows[compared]["progress"]["state"] == "never_run"
    assert len(_going(temporal)) == len(rows)


async def test_stopping_a_comparison_stops_what_only_it_needs_and_keeps_what_ended(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    alone, shared = await _ready(app, client, 2)
    stopped, other = await _start(client, alone, shared), await _start(client, shared)
    first, needed = _going(temporal)
    assert [first.task.key, needed.task.key] == [alone, shared]
    await end_run(client, first, "cfg-1", reached=RARE)
    [going] = _going(temporal, first, needed)  # the default's turn on the same task

    asked = [await client.post(f"{COMPARISONS}/{stopped}/stop") for _ in range(2)]

    assert [each.status_code for each in asked] == [HTTPStatus.OK] * 2
    assert {id_ for id_, (_, run) in temporal.inputs.items() if run == going} == set(temporal.cancelled)
    await end_run(client, going, "cfg-1", outcome="stopped")
    assert _going(temporal, first, needed, going) == []  # nothing more starts on its task
    read = await _read(client, stopped)
    assert (read["state"], _counts(read)) == ("stopped", {"on": (1, 1), "default": (0, 0)})
    await fill_through(client, temporal, "cfg-1", (first, going), reached=RARE)
    assert (await _read(client, other))["state"] == "finished"


async def test_stopping_a_comparison_leaves_a_run_the_timeline_counts_on(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await _ready(app, client)
    comparison_id = await _start(client, key)
    [first] = _going(temporal)
    await end_run(client, first, "cfg-1", reached=RARE)
    assert _arms(_going(temporal, first)) == ["default"]
    assert (await client.post(f"{URL}/run", json={"task_key": key})).status_code == HTTPStatus.OK

    await client.post(f"{COMPARISONS}/{comparison_id}/stop")

    assert temporal.cancelled == []


async def test_a_run_a_person_stopped_counts_nowhere_and_is_replaced(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    [key] = await _ready(app, client)
    comparison_id = await _start(client, key)
    [first] = _going(temporal)
    await end_run(client, first, "cfg-1", reached=RARE, outcome="stopped")

    runs = await fill_through(client, temporal, "cfg-1", (first,), reached=RARE)

    assert _arms(runs) == ["on", "on", "default", "on", "default"]
    listed = await client.get(f"{COMPARISONS}/{comparison_id}/runs", params={"limit": 2, "offset": 3})
    assert listed.headers["X-Total-Count"] == str(len(runs))
    assert [run["not_counted"] for run in listed.json()] == [None, "stopped"]
    assert _counts(await _read(client, comparison_id)) == {"on": (2, 2), "default": (2, 2)}


async def test_a_task_whose_run_succeeds_without_reaching_the_experiment_is_left_out_and_the_others_go_on(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    missed, kept = await _ready(app, client, 2)
    comparison_id = await _start(client, missed, kept)
    [first, *_] = _going(temporal)
    assert first.task.key == missed
    await end_run(client, first, "cfg-1")

    runs = await fill_through(client, temporal, "cfg-1", (first,), reached=RARE)

    assert {run.task.key for run in runs[1:]} == {kept}
    read = await _read(client, comparison_id)
    assert (read["state"], read["runs"], _counts(read)) == ("finished", 4, {"on": (2, 2), "default": (2, 2)})
    assert [bool(task["left_out"]) for task in read["task_results"]] == [True, False]
    preview = (await client.get(PREVIEW, params=_ask(missed))).json()
    assert (preview["runs"], [task["key"] for task in preview["left_out"]]) == (0, [missed])


@pytest.mark.parametrize(
    ("declared", "renamed"), [("  rare:", "  common:"), ('"on": {probability: 0.0', '"off": {probability: 0.0')]
)
async def test_a_comparison_ends_early_once_the_project_no_longer_declares_what_it_compares(  # noqa: PLR0913, PLR0917
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, checkout: Path, declared: str, renamed: str
) -> None:
    [key] = await _ready(app, client)
    comparison_id = await _start(client, key)
    [first] = _going(temporal)
    project = checkout / ".fact" / "project.yaml"
    text = project.read_text(encoding="utf-8")
    assert declared in text
    project.write_text(text.replace(declared, renamed), encoding="utf-8")
    await make_current(app, client, "cfg-2")
    await end_run(client, first, "cfg-1", reached=RARE)

    runs = await fill_through(client, temporal, "cfg-2", (first,))

    assert _arms(runs[1:]) == ["default", "default"]  # cfg-2's own point
    read = await _read(client, comparison_id)
    assert (read["state"], read["results"][0]["ended"]) == ("ended_early", 1)
    assert RARE in read["end_reason"]


async def test_a_waiting_comparison_says_why(app: FastAPI, client: AsyncClient, temporal: FakeTemporal) -> None:
    await hold_issues(app, keep=NEXT)
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(paused=True))
        await session.commit()
    await make_current(app, client, "cfg-1")
    comparison_id = await _start(client, *await add_tasks(client, 1))
    read = await _read(client, comparison_id)
    assert (read["state"], read["waits_for"]) == ("waiting", "paused")

    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == PROJECT).values(paused=False))
        await session.commit()

    assert (await _read(client, comparison_id))["waits_for"] == "ready_tasks"
    assert benchmark_runs(temporal) == []


@pytest.mark.parametrize(
    ("changed", "refused"),
    [
        ({"experiment": "nope"}, HTTPStatus.NOT_FOUND),
        ({"variants": ["nope"]}, HTTPStatus.UNPROCESSABLE_CONTENT),
        ({"variants": ["default"]}, HTTPStatus.UNPROCESSABLE_CONTENT),
        ({"tasks": []}, HTTPStatus.UNPROCESSABLE_CONTENT),
        ({"tasks": [f"gh:acme/app#{NEXT}"]}, HTTPStatus.UNPROCESSABLE_CONTENT),
    ],
)
async def test_a_comparison_that_cannot_run_is_refused_with_the_reason(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, changed: dict[str, Any], refused: HTTPStatus
) -> None:
    ask = _ask(*await _ready(app, client)) | changed

    answers = [await client.post(COMPARISONS, json=ask), await client.get(PREVIEW, params=ask)]

    assert [answer.status_code for answer in answers] == [refused] * 2
    assert all(isinstance(answer.json()["detail"], str) for answer in answers)
    assert benchmark_runs(temporal) == []
