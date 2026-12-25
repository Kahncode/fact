"""
A comparison (Compare) runs to its end through the versions made current meanwhile (`fact.api.benchmark_fills`).

Its variants run in turn and before a new version's own points; asked again while it goes, it is joined; a variant the
project no longer declares ends it.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from benchmark_env by name

from http import HTTPStatus
from pathlib import Path

from benchmark_env import (
    FACT,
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
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import FakeTemporal


def _variant(run: RunInput) -> str:
    assigned = run.experiments.get("always")
    return str(assigned.variant) if assigned else "default"


async def _compare(client: AsyncClient) -> None:
    compared = await client.post(f"{URL}/compare", json={"experiment": "always"})
    assert compared.status_code == HTTPStatus.OK, compared.text


async def _comparing(app: FastAPI, client: AsyncClient, temporal: FakeTemporal) -> tuple[str, list[RunInput]]:
    """Start a comparison at cfg-1, whose own point is full; return its task and the runs before it."""
    await hold_issues(app)
    [key] = await add_tasks(client, 1)
    await make_current(app, client, "cfg-1")
    before = await fill_through(client, temporal, "cfg-1")
    await _compare(client)
    return key, before


async def test_a_comparison_goes_on_through_a_new_version_its_variants_in_turn_and_first(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    key, before = await _comparing(app, client, temporal)
    [first] = [run for run in benchmark_runs(temporal) if run not in before]
    await make_current(app, client, "cfg-2")
    await _compare(client)  # joins the one going: no other points
    await end_run(client, first, "cfg-1")

    runs = (await fill_through(client, temporal, "cfg-2", (*before, first)))[len(before) :]

    # the comparison's 4, each variant in turn, then cfg-2's own 2
    assert [_variant(run) for run in runs] == ["on", "default", "on", "default", "default", "default"]
    points = (await client.get(f"{URL}/tasks/{key}/points")).json()
    ran = {p["variant"]: [r["config_version"] for r in p["run_list"]] for p in points if p["experiment"]}
    assert ran == {"on": ["cfg-1", "cfg-2"], "default": ["cfg-2", "cfg-2"]}
    assert {r["fact_version"] for p in points for r in p["run_list"]} == {FACT}
    assert [(p["config_version"], p["runs"]) for p in points if not p["experiment"]] == [("cfg-1", 2), ("cfg-2", 2)]
    assert (await client.get(f"{URL}/fill")).json() is None


async def test_a_comparison_ends_once_the_project_no_longer_declares_its_variant(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, checkout: Path
) -> None:
    key, before = await _comparing(app, client, temporal)
    [first] = [run for run in benchmark_runs(temporal) if run not in before]
    project = checkout / ".fact" / "project.yaml"
    text = project.read_text(encoding="utf-8")
    assert "  always:" in text
    project.write_text(text.replace("  always:", "  renamed:"), encoding="utf-8")
    await make_current(app, client, "cfg-2")
    await end_run(client, first, "cfg-1")

    await fill_through(client, temporal, "cfg-2", (*before, first))

    points = (await client.get(f"{URL}/tasks/{key}/points")).json()
    assert [(p["variant"], p["runs"]) for p in points] == [(None, 2), ("on", 1), ("default", 0), (None, 2)]
    assert (await client.get(f"{URL}/fill")).json() is None
