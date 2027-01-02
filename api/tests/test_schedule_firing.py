"""
Scheduled tasks fire through Temporal Schedules: the task sync keeps one per file, and a fire marks it due.

The Schedules are checked on Temporal's local dev server (the time-skipping one does not implement them).
"""

from collections.abc import AsyncIterator, Iterator
from datetime import datetime
from http import HTTPStatus
from pathlib import Path

import pytest
import temporal_server
from fact.api.mirror import store
from fact.api.schedule_firing import ScheduleSync, Wanted, put_schedules, sync_schedules
from fact.api.sync.budget import Deadline
from fact.core.activity_contract import FIRE_SCHEDULE
from fact.core.builtin_workflows import builtin_queue
from fact.core.enums import ProjectStatus
from fact.core.github import app as github_app
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.task_mirror_models import MirroredTask
from fake_schedules import FakeSchedules
from fastapi import FastAPI
from httpx import AsyncClient
from pass_env import sync_pass
from runner_github_env import runner_headers
from scheduler_env import add_run, write_config
from sqlalchemy import update
from task_repo import PROJECT, write
from temporalio.client import Client, Schedule, ScheduleActionStartWorkflow, ScheduleSpec, ScheduleState

KEY = f"fact:{PROJECT}/nightly"
SCHEDULE_ID = f"fact-schedule-{PROJECT}-nightly"
SCHEDULE = 'title: Nightly bump\ncron: "{cron}"\nworkflow: standard\nbody: Bump the dependencies.\n'


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home)))
    reset_settings()
    yield Settings()
    reset_settings()


class LocalTemporal:
    """A `TemporalConnection` over the test's dev server, whose one namespace stands for project acme's."""

    address = "local-dev-server"

    def __init__(self, client: Client) -> None:
        self._client = client

    async def client(self, namespace: str | None = None) -> Client | FakeSchedules:
        return self._client if namespace == f"fact-{PROJECT}" else FakeSchedules()


@pytest.fixture
async def temporal() -> AsyncIterator[Client]:
    async with await temporal_server.start_local() as env:
        yield env.client


async def _sync(app: FastAPI, client: Client) -> None:
    connection = LocalTemporal(client)
    await sync_pass(app.state.settings, app.state.sessions, github_app.shared_app(), Deadline(60), connection)


async def _fact_schedules(client: Client) -> list[str]:
    return [s.id async for s in await client.list_schedules() if s.id.startswith("fact-schedule-")]


async def test_a_sync_pass_keeps_one_schedule_per_scheduled_task(
    app: FastAPI, acme_home: Path, temporal: Client
) -> None:
    write(acme_home, {".fact/schedules/nightly.yaml": SCHEDULE.format(cron="0 3 * * *")})
    await _sync(app, temporal)

    described = await temporal.get_schedule_handle(SCHEDULE_ID).describe()
    action = described.schedule.action
    assert isinstance(action, ScheduleActionStartWorkflow)
    assert (action.workflow, action.task_queue) == (FIRE_SCHEDULE, builtin_queue(PROJECT))
    assert described.schedule.spec.time_zone_name == "UTC"
    fires = [t.hour for t in described.info.next_action_times]
    assert fires
    assert set(fires) == {3}

    write(acme_home, {".fact/schedules/nightly.yaml": SCHEDULE.format(cron="0 5 * * *")})
    await _sync(app, temporal)

    described = await temporal.get_schedule_handle(SCHEDULE_ID).describe()
    assert {t.hour for t in described.info.next_action_times} == {5}

    (acme_home / ".fact/schedules/nightly.yaml").unlink()
    await _sync(app, temporal)

    assert await _fact_schedules(temporal) == []


async def test_pausing_the_project_pauses_its_schedules_through_later_syncs_and_resuming_unpauses_them(
    app: FastAPI, client: AsyncClient, acme_home: Path, temporal: Client
) -> None:
    write(acme_home, {".fact/schedules/nightly.yaml": SCHEDULE.format(cron="0 3 * * *")})
    await _sync(app, temporal)
    await add_run(client, 1, "gh:acme/app#1", status="running")  # else the project is quiet: the pass skips it
    app.state.temporal = LocalTemporal(temporal)

    async def paused() -> bool:
        return (await temporal.get_schedule_handle(SCHEDULE_ID).describe()).schedule.state.paused

    await client.post(f"/api/v1/projects/{PROJECT}/pause")
    assert await paused()
    write(acme_home, {".fact/schedules/nightly.yaml": SCHEDULE.format(cron="0 5 * * *")})
    await _sync(app, temporal)
    assert await paused()

    await client.post(f"/api/v1/projects/{PROJECT}/resume")
    assert not await paused()


class PausedMeanwhile(FakeSchedules):
    """A Temporal whose first answer comes after a person paused every project."""

    def __init__(self, app: FastAPI) -> None:
        super().__init__()
        self._app, self._paused = app, False

    async def client(self, _namespace: str | None = None) -> PausedMeanwhile:
        if not self._paused:
            self._paused = True
            async with self._app.state.sessions() as session:
                await session.execute(update(Project).values(paused=True))
                await session.commit()
        return self


async def test_a_sync_that_read_the_project_before_its_pause_leaves_its_schedules_paused(app: FastAPI) -> None:
    temporal = PausedMeanwhile(app)
    async with app.state.sessions() as session:
        session.add(MirroredTask(key=KEY, project=PROJECT, cron="0 3 * * *"))
        await session.commit()

        await sync_schedules(session, temporal, PROJECT)

    assert temporal.schedules[SCHEDULE_ID].state.paused


async def test_the_task_list_reads_the_next_fire_from_the_temporal_schedule(
    app: FastAPI, client: AsyncClient, acme_home: Path, temporal: Client
) -> None:
    write(acme_home, {".fact/schedules/nightly.yaml": SCHEDULE.format(cron="17 3 * * *")})
    await _sync(app, temporal)
    app.state.temporal = LocalTemporal(temporal)

    listed = (await client.get(f"/api/v1/projects/{PROJECT}/tasks")).json()["tasks"]

    schedule = next(t["schedule"] for t in listed if t["key"] == KEY)
    described = await temporal.get_schedule_handle(SCHEDULE_ID).describe()
    assert schedule["next_fire_from"] == "temporal"
    assert datetime.fromisoformat(schedule["next_fire"]) == min(described.info.next_action_times)
    assert schedule["file"] == ".fact/schedules/nightly.yaml"


async def _fire(client: AsyncClient, key: str, runner: dict[str, str]) -> tuple[int, dict[str, object]]:
    response = await client.post(f"/api/v1/tasks/{key.replace('#', '%23')}/fire", headers=runner)
    return response.status_code, response.json()


async def test_a_fire_marks_the_task_due_and_a_second_one_coalesces(
    app: FastAPI, client: AsyncClient, acme_home: Path
) -> None:
    write(acme_home, {".fact/schedules/nightly.yaml": SCHEDULE.format(cron="0 3 * * *")})
    await sync_pass(app.state.settings, app.state.sessions, github_app.shared_app(), Deadline(60))

    runner = await runner_headers(app, f"{PROJECT}/local")
    code, first = await _fire(client, KEY, runner)
    assert (code, first["coalesced"]) == (HTTPStatus.OK, False)
    code, second = await _fire(client, KEY, runner)
    assert (code, second["coalesced"], second["due_since"]) == (HTTPStatus.OK, True, first["due_since"])

    async with app.state.sessions() as session:
        row = await store.find(session, KEY)
        assert row is not None
        assert row.due_since is not None


@pytest.mark.parametrize("key", [f"fact:{PROJECT}/unknown", "gh:acme/app#1", "task:M1-02"])
async def test_firing_anything_but_a_scheduled_task_is_404(app: FastAPI, client: AsyncClient, key: str) -> None:
    code, _ = await _fire(client, key, await runner_headers(app, f"{PROJECT}/local"))
    assert code == HTTPStatus.NOT_FOUND


async def test_a_schedule_of_an_older_format_is_rewritten(temporal: Client) -> None:
    wanted = Wanted(PROJECT, SCHEDULE_ID, KEY, "0 3 * * *")
    old = Schedule(  # in step by key and cron, but built by an older version of the code: another queue
        action=ScheduleActionStartWorkflow(FIRE_SCHEDULE, KEY, id="fire-old", task_queue="old-queue"),
        spec=ScheduleSpec(cron_expressions=[wanted.cron], time_zone_name="UTC"),
        state=ScheduleState(note=f"{KEY} at {wanted.cron!r} (UTC)"),
    )
    await temporal.create_schedule(SCHEDULE_ID, old)

    done = ScheduleSync()
    await put_schedules(temporal, {SCHEDULE_ID: wanted}, done)

    assert done.updated == [SCHEDULE_ID]
    action = (await temporal.get_schedule_handle(SCHEDULE_ID).describe()).schedule.action
    assert isinstance(action, ScheduleActionStartWorkflow)
    assert action.task_queue == builtin_queue(PROJECT)


class PerNamespace:
    """A `TemporalConnection` with Schedules of its own per namespace; the ones in `down` answer no call."""

    address = "test"

    def __init__(self, *down: str) -> None:
        self.clients: dict[str | None, FakeSchedules] = {}
        self.down = down

    async def client(self, namespace: str | None = None) -> FakeSchedules:
        found = self.clients.setdefault(namespace, FakeSchedules())
        found.schedules_down = namespace in self.down
        return found


async def test_each_projects_schedules_are_in_its_own_namespace_and_one_out_of_reach_leaves_the_others(
    app: FastAPI,
) -> None:
    async with app.state.sessions() as session:
        for name in ("a", "a-b", "down"):
            session.add(Project(name=name, home_repo=f"o/{name}", status=ProjectStatus.ACTIVE))
        session.add(MirroredTask(key="fact:a/b-c", project="a", cron="0 3 * * *"))
        session.add(MirroredTask(key="fact:a-b/c", project="a-b", cron="0 5 * * *"))
        session.add(MirroredTask(key="fact:down/x", project="down", cron="0 5 * * *"))
        await session.commit()
        temporal = PerNamespace("fact-down")

        for name in ("down", "a", "a-b"):
            await sync_schedules(session, temporal, name)

    kept = {n: {i: s.action.args for i, s in c.schedules.items()} for n, c in temporal.clients.items() if c.schedules}
    assert kept == {  # the two share an id, each in its namespace
        "fact-a": {"fact-schedule-a-b-c": ["fact:a/b-c"]},
        "fact-a-b": {"fact-schedule-a-b-c": ["fact:a-b/c"]},
    }


async def test_a_runner_fires_only_its_own_projects_tasks(app: FastAPI, client: AsyncClient, acme_home: Path) -> None:
    write(acme_home, {".fact/schedules/nightly.yaml": SCHEDULE.format(cron="0 3 * * *")})
    await sync_pass(app.state.settings, app.state.sessions, github_app.shared_app(), Deadline(60))

    code, _ = await _fire(client, KEY, await runner_headers(app, "elsewhere/local"))

    assert code == HTTPStatus.FORBIDDEN
    async with app.state.sessions() as session:
        row = await store.find(session, KEY)
    assert row is not None
    assert row.due_since is None
