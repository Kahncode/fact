"""
Shared by the comparison tests: acme's `rare` compared, whose variant `on` no run gets by chance.

A version is made current before the benchmark tasks are added, so no fill runs but where a test asks for one.
"""

from http import HTTPStatus
from typing import Any

from benchmark_env import add_tasks, benchmark_runs, hold_issues, make_current
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import POOL, FakeTemporal
from task_repo import PROJECT

COMPARISONS = f"/api/v1/projects/{PROJECT}/comparisons"
PREVIEW = f"/api/v1/projects/{PROJECT}/comparison-preview"
RARE = "rare"


async def ready(app: FastAPI, client: AsyncClient, tasks: int = 1) -> list[str]:
    await hold_issues(app)
    await make_current(app, client, "cfg-1")
    return await add_tasks(client, tasks)


def setup(variant: str, pool: str = POOL) -> dict[str, str]:
    return {"variant": variant, "pool": pool}


def ask(*tasks: str, each: int = 2) -> dict[str, Any]:
    """Ask for `rare`'s variant `on` against the default, on acme's one pool."""
    return {"experiment": RARE, "setups": [setup("on"), setup("default")], "tasks": list(tasks), "runs_each": each}


def as_query(asked: dict[str, Any]) -> dict[str, Any]:
    """Return what a start takes as its preview takes it."""
    given = {name: value for name, value in asked.items() if value is not None}
    return given | {"setups": [f"{each['variant']}@{each['pool']}" for each in asked["setups"]]}


async def start_comparison(client: AsyncClient, *tasks: str, each: int = 2) -> int:
    started = await client.post(COMPARISONS, json=ask(*tasks, each=each))
    assert started.status_code == HTTPStatus.CREATED, started.text
    return started.json()["id"]


async def read_comparison(client: AsyncClient, comparison_id: int) -> dict[str, Any]:
    return (await client.get(f"{COMPARISONS}/{comparison_id}")).json()


def going_runs(temporal: FakeTemporal, *ended: RunInput) -> list[RunInput]:
    return [run for run in benchmark_runs(temporal) if run not in ended]


def arms(runs: list[RunInput]) -> list[str]:
    """Each run's variant of `rare`; a benchmark run is given no other experiment's (`always` gives a live run "on")."""
    assert all(run.experiments.keys() <= {RARE} for run in runs)
    return [run.experiments[RARE].variant if RARE in run.experiments else "default" for run in runs]


def counts(read: dict[str, Any]) -> dict[str, tuple[int, int]]:
    return {arm["setup"]: (arm["ended"], arm["succeeded"]) for arm in read["results"]}
