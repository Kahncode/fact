"""
A results chat's endings that start runs (`fact.api.routers.results_endings`): Run more, Compare and Run.

The world is the comparisons' (`comparison_env`): acme's `rare`, whose variant `on` no run gets by chance.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from benchmark_env by name

from http import HTTPStatus

from benchmark_env import (
    benchmark_runs,
    fill_through,
    settings,  # noqa: F401 - fixture
    temporal,  # noqa: F401 - fixture
)
from comparison_env import RARE, arms, read_comparison, ready, start_comparison
from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import task_row
from results_chat_env import as_role, open_chat, propose, read_chat, take
from scheduler_env import FakeTemporal


async def test_run_more_starts_the_runs_its_button_names_never_one_done(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    key = (await ready(app, client))[0]
    comparison = await start_comparison(client, key, each=1)
    done = await fill_through(client, temporal, "cfg-1", reached=RARE)
    async with await as_role(app, "member") as ada:  # who writes in the project starts runs
        chat = await open_chat(ada, "comparison", str(comparison))
        assert temporal.inputs[temporal.started[-1]][0] == "chat"
        await propose(app, chat["run_id"], "run_more", runs_each=3)
        offer = (await read_chat(ada, chat["key"]))["offer"]
        assert (offer["label"], offer["runs"], offer["changes"]) == ("Run more: 4 runs", 4, False)
        assert benchmark_runs(temporal) == done  # nothing starts before the click

        other = await take(ada, chat["run_id"], "start", "run_more", runs=6)
        assert other.status_code == HTTPStatus.CONFLICT  # not what the button named
        assert "4 runs" in other.json()["detail"]
        started = await take(ada, chat["run_id"], "start", "run_more", runs=4)

    assert started.status_code == HTTPStatus.OK, started.text
    added = (await fill_through(client, temporal, "cfg-1", tuple(done), reached=RARE))[len(done) :]
    assert sorted(arms(added)) == ["default", "default", "on", "on"]
    read = await read_comparison(client, started.json()["comparison"])
    assert (read["state"], read["runs_ended"], read["runs"]) == ("finished", 6, 6)
    assert (await task_row(app, chat["key"]))[:2] == ("closed", "completed")
    ended = await read_chat(client, chat["key"])
    assert (ended["state"], ended["taken"]["runs"], ended["offer"]) == ("ended", 4, None)
    async with app.state.sessions() as session:
        run = await session.get(Run, chat["run_id"])
        assert run is not None
        assert run.workflow_id in temporal.cancelled  # its session is settled
    twice = await take(client, chat["run_id"], "start", "run_more", runs=4)
    assert twice.status_code == HTTPStatus.CONFLICT


async def test_compare_starts_the_runs_its_button_names(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    key = (await ready(app, client))[0]
    chat = await open_chat(client, "benchmark", key.rpartition("/")[2])
    await propose(app, chat["run_id"], "compare", experiment=RARE, variants=["on"], runs_each=1)
    offer = (await read_chat(client, chat["key"]))["offer"]
    assert (offer["label"], offer["runs"], offer["changes"]) == ("Compare: 2 runs", 2, False)

    started = await take(client, chat["run_id"], "start", "compare", runs=2)

    assert started.status_code == HTTPStatus.OK, started.text
    runs = await fill_through(client, temporal, "cfg-1", reached=RARE)
    assert sorted(arms(runs)) == ["default", "on"]
    assert {run.task.key for run in runs} == {key}
    read = await read_comparison(client, started.json()["comparison"])
    assert (read["state"], read["runs_ended"], read["runs"]) == ("finished", 2, 2)


async def test_run_fills_the_benchmark_task_once(app: FastAPI, client: AsyncClient, temporal: FakeTemporal) -> None:
    key = (await ready(app, client))[0]
    chat = await open_chat(client, "benchmark", key.rpartition("/")[2])
    assert temporal.inputs[temporal.started[-1]][0] == "chat"
    await propose(app, chat["run_id"], "run")
    assert (await read_chat(client, chat["key"]))["offer"]["label"] == "Run: 2 runs"

    started = await take(client, chat["run_id"], "start", "run", runs=2)

    assert started.json() == {"comparison": None, "runs": 2}
    assert [run.task.key for run in await fill_through(client, temporal, "cfg-1")] == [key, key]
    following = await open_chat(client, "benchmark", key.rpartition("/")[2])
    await propose(app, following["run_id"], "run")
    offer = (await read_chat(client, following["key"]))["offer"]
    assert (offer["runs"], offer["refused"]) == (None, "Every run it names is already done or going.")


async def test_a_comparison_the_agent_names_wrongly_is_refused_with_why(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    key = (await ready(app, client))[0]
    chat = await open_chat(client, "benchmark", key.rpartition("/")[2])
    await propose(app, chat["run_id"], "compare", experiment=RARE, variants=["off"], runs_each=1)

    offer = (await read_chat(client, chat["key"]))["offer"]

    assert "has no variant off" in offer["refused"]
    taken = await take(client, chat["run_id"], "start", "compare", runs=2)
    assert taken.status_code == HTTPStatus.CONFLICT
    assert benchmark_runs(temporal) == []
