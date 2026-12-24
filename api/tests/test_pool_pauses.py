"""
A runner pool's pause: a runner writes it until a time, later only; a person's has no end and a person clears it.

A person is an admin of the pool's project or a factory admin; no runner shortens their pause.

While it lasts `start_next` starts no new task in the pool, and only in it, and grants no slot to a run it holds: only a
run a person started during it goes on. Acme has a second pool `cloud` beside its pool `local`, where its issues run; Temporal is a fake recording
each start.
"""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api import organizations
from fact.api.auth import pool_tokens
from fact.api.scheduler import start_next, start_ready
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.models import Project
from fact.core.scheduler import Hold
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from mirror_github import FakeApp
from people import admin_cookie, cookie_headers
from people import person as add_person
from scheduler_env import FakeTemporal, connect_runner, declare_pools, write_config
from sqlalchemy import select
from task_repo import PROJECT

POOL, CLOUD = "acme/local", "acme/cloud"
PAUSE = "/api/v1/pools/acme/local/pause"
UNTIL = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=1)
REASON = "five_hour 91% (reserve 10%)"


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    declare_pools(checkout, "{name: cloud}", "{name: local, max_concurrent_runs: 1}")
    config = write_config(tmp_path, checkout)
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    return app.state.temporal


async def _runner(app: FastAPI, pool: str = POOL, machine: str = "pc-1") -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "test")).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": machine}


@pytest.fixture
async def person(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Call as a factory admin signed in to the UI: the session cookie, from the API's own origin."""
    headers = cookie_headers(await admin_cookie(app), "http://test")
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as c:
        yield c


def _body(until: datetime, reason: str = REASON) -> dict[str, str]:
    return {"until": until.isoformat(), "reason": reason}


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


async def test_a_runner_of_the_pool_pauses_it_and_only_ever_moves_the_end_later(
    app: FastAPI, client: AsyncClient
) -> None:
    runner = await _runner(app)

    first = await client.put(PAUSE, json=_body(UNTIL), headers=runner)
    earlier = await client.put(PAUSE, json=_body(UNTIL - timedelta(minutes=30), "stale"), headers=runner)
    other_pool = await client.put(PAUSE, json=_body(UNTIL), headers=await _runner(app, CLOUD))

    assert first.status_code == HTTPStatus.OK, first.text
    pause = first.json()["pause"]
    assert (pause["pool"], pause["reason"], pause["set_by"]) == (POOL, REASON, "runner pc-1")
    assert datetime.fromisoformat(pause["paused_until"]) == UNTIL
    assert (earlier.json()["changed"], earlier.json()["pause"]) == (False, pause)  # left as it was
    assert other_pool.status_code == HTTPStatus.FORBIDDEN
    later = await client.put(PAUSE, json=_body(UNTIL + timedelta(hours=1), "weekly"), headers=runner)
    assert (later.json()["changed"], later.json()["pause"]["reason"]) == (True, "weekly")
    assert (await client.put("/api/v1/pools/acme/gone/pause", json=_body(UNTIL))).status_code == HTTPStatus.NOT_FOUND


async def _hold(client: AsyncClient, run_id: str) -> dict | None:
    response = await client.get(f"/api/v1/runs/{run_id}/pool-hold")
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()["hold"]


async def test_a_paused_pool_holds_the_runs_going_on_until_it_ends_but_not_a_run_a_person_started_during_it(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(datetime.now(UTC) - timedelta(minutes=1))
    monkeypatch.setattr("fact.api.pool_pauses.utcnow", clock)
    held = (await start_next(app.state, PROJECT)).started[0]  # cap 1: #4 holds the slot
    away = _body(clock.now + timedelta(hours=1))  # its other pool is paused too: the run waits for the first to end
    await client.put("/api/v1/pools/acme/cloud/pause", json=away, headers=await _runner(app, CLOUD, "cloud-1"))
    await client.put(PAUSE, json=_body(clock.now + timedelta(minutes=10)), headers=await _runner(app))
    assert (await _hold(client, held.run_id))["pool"] == POOL  # its next runner step waits
    await client.post(f"/api/v1/runs/{held.run_id}/slot", json={"ask": False})  # held: it gives its slot back
    await client.post(f"/api/v1/runs/{held.run_id}/slot", json={"ask": True})  # and asks for one: not granted
    assert (await start_next(app.state, PROJECT)).hold == Hold.POOL_PAUSED
    row = next(r for r in (await client.get("/api/v1/runs")).json() if r["id"] == held.run_id)
    assert datetime.fromisoformat(row["pool_hold"]["paused_until"]) == clock.now + timedelta(minutes=10)

    mine = await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6"})  # a person's start: never held
    assert mine.status_code in {HTTPStatus.OK, HTTPStatus.CREATED}, mine.text
    later = _body(clock.now + timedelta(minutes=20), "weekly")
    await client.put(PAUSE, json=later, headers=await _runner(app))  # the pause goes on, moved later
    await client.post(f"/api/v1/runs/{mine.json()['run_id']}/slot", json={"ask": False})
    await client.post(f"/api/v1/runs/{mine.json()['run_id']}/slot", json={"ask": True})
    assert await _hold(client, mine.json()["run_id"]) is None
    assert temporal.signals == [(mine.json()["workflow_id"], "slot_granted")]  # the person's run, not the held one

    await client.post(f"/api/v1/runs/{mine.json()['run_id']}/slot", json={"ask": False})
    clock.now += timedelta(minutes=20, seconds=1)  # the pause ended: the next pass grants the run it held
    await start_ready(app.state, PROJECT)
    assert temporal.signals[1:] == [(held.workflow_id, "slot_granted")]
    assert len(temporal.started) == 2  # noqa: PLR2004 - #4 and the person's #6: no new task took the slot


async def test_a_pause_of_another_pool_of_the_project_leaves_the_pool_available(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await client.put("/api/v1/pools/acme/cloud/pause", json=_body(UNTIL), headers=await _runner(app, CLOUD, "cloud-1"))

    listed = {p["name"]: p["pause"] for p in (await client.get("/api/v1/pools")).json()}
    preview = (await client.get("/api/v1/scheduler/preview")).json()
    result = await start_next(app.state, PROJECT)

    assert (listed[POOL], listed[CLOUD]["set_by"]) == (None, "runner cloud-1")
    assert next(p for p in preview["pools"] if p["pool"] == POOL)["pause"] is None
    assert (result.hold, len(result.started), len(temporal.started)) == (None, 1, 1)


async def test_a_pause_that_ended_holds_the_pool_no_more_at_the_next_start_ready(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(datetime.now(UTC))
    monkeypatch.setattr("fact.api.pool_pauses.utcnow", clock)
    await client.put(PAUSE, json=_body(clock.now + timedelta(minutes=10)), headers=await _runner(app))
    await start_ready(app.state, PROJECT)
    assert temporal.started == []

    clock.now += timedelta(minutes=10, seconds=1)
    await start_ready(app.state, PROJECT)

    assert temporal.started == ["run-gh-acme-app-4-1"]


async def _as(app: FastAPI, cookie: str) -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))


async def test_a_project_admin_pauses_its_pool_with_no_end_and_resumes_it_a_member_cannot(
    app: FastAPI, temporal: FakeTemporal
) -> None:
    async with app.state.sessions() as session, session.begin():  # out of the dev organization: roles count
        acme = await session.scalar(select(Project).where(Project.name == "acme"))
        assert acme is not None
        acme.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
    admin = await _as(app, await add_person(app, "ada", {"acme": "admin"}, login="ada"))
    member = await _as(app, await add_person(app, "bob", {"acme": "member"}, login="bob"))
    stranger = await _as(app, await add_person(app, "cy", login="cy"))
    async with admin, member, stranger:
        reason = {"reason": "moving the PC"}
        assert (await member.put(PAUSE, json=reason)).status_code == HTTPStatus.FORBIDDEN
        assert (await stranger.put(PAUSE, json=reason)).status_code == HTTPStatus.NOT_FOUND
        assert (await admin.put(PAUSE, json=_body(UNTIL))).status_code == HTTPStatus.UNPROCESSABLE_CONTENT  # no end

        paused = await admin.put(PAUSE, json=reason)

        assert paused.status_code == HTTPStatus.OK, paused.text
        pause = paused.json()["pause"]
        assert (pause["paused_until"], pause["set_by"], pause["reason"]) == (None, "person ada", "moving the PC")
        result = await start_next(app.state, PROJECT)
        assert (result.hold, temporal.started) == (Hold.RUNNERS, [])  # `cloud` has no runner
        assert "until resumed" in result.reason
        listed = next(p for p in (await admin.get("/api/v1/pools/acme")).json() if p["name"] == POOL)
        assert listed["pause"] == pause
        assert (await member.delete(PAUSE)).status_code == HTTPStatus.FORBIDDEN

        resumed = await admin.delete(PAUSE)

        assert resumed.status_code == HTTPStatus.NO_CONTENT
        assert temporal.started == ["run-gh-acme-app-4-1"]  # filled after the response, with no sync pass


async def test_a_runner_only_moves_its_timed_pause_later_and_never_shortens_a_persons(
    app: FastAPI, client: AsyncClient, person: AsyncClient, temporal: FakeTemporal
) -> None:
    runner = await _runner(app)
    await client.put(PAUSE, json=_body(UNTIL), headers=runner)
    assert (await client.put(PAUSE, json={"reason": "no end"}, headers=runner)).status_code == (
        HTTPStatus.UNPROCESSABLE_CONTENT  # a runner's pause has a time
    )
    held = await person.put(PAUSE, json={"reason": "a person"})
    assert (held.json()["changed"], held.json()["pause"]["paused_until"]) == (True, None)

    later = await client.put(PAUSE, json=_body(UNTIL + timedelta(days=30), "weekly"), headers=runner)

    assert (later.json()["changed"], later.json()["pause"]) == (False, held.json()["pause"])
    assert (await client.delete(PAUSE, headers=runner)).status_code == HTTPStatus.FORBIDDEN
    assert temporal.started == []
    assert (await person.delete(PAUSE)).status_code == HTTPStatus.NO_CONTENT
    assert next(p for p in (await client.get("/api/v1/pools")).json() if p["name"] == POOL)["pause"] is None


async def test_a_runner_configuration_error_holds_a_run_a_person_started_during_the_pause_before_it(
    client: AsyncClient, person: AsyncClient, temporal: FakeTemporal
) -> None:
    await person.put(PAUSE, json={"reason": "maintenance"})
    mine = (await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6"})).json()["run_id"]
    assert (len(temporal.started), await _hold(client, mine)) == (1, None)

    raised = await client.post(f"/api/v1/runs/{mine}/runner-configuration-error", json={"reason": "no deploy key"})

    assert raised.status_code == HTTPStatus.OK, raised.text
    assert (await _hold(client, mine))["pool"] == POOL  # its next session would meet the same error
