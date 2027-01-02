"""
A harness of a pool paused for its usage: it holds only the runs that need it (`fact.api.harness_pauses`).

Acme has one pool, `local`, whose machine signs in to Claude Code and Codex. What its `standard` needs is what a test
reports; Temporal is a fake recording each start and each grant.
"""

import json
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.core.audit_models import AuditEntry
from fact.core.capacity import SignIn
from fact.core.harness_needs import HarnessOption, SessionNeed, WorkflowNeeds
from fact.core.runner_models import HarnessPause
from fact.core.scheduler import Hold
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from mirror_github import FakeApp
from pass_env import sync_pass
from people import admin_cookie, cookie_headers
from routing_env import BUILD_ID
from runner_github_env import runner_headers
from scheduler_env import FakeTemporal, connect_runner, declare_pools, write_config
from sqlalchemy import select
from task_repo import PROJECT

POOL = "acme/local"
CLAUDE, CODEX = HarnessOption(name="claude-code", label="Claude Code"), HarnessOption(name="codex", label="Codex")
BY_KEY = HarnessOption(name="my agent?", label="My agent", signs_in=False, secrets=("AGENT_KEY", "OTHER_KEY"))
UNTIL = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=1)
SIGN_INS: Mapping[str, SignIn] = {"claude-code": "subscription", "codex": "subscription"}


def _path(option: HarnessOption) -> str:
    return f"/api/v1/pools/{POOL}/harnesses/{quote(option.key, safe='')}/pause"


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    declare_pools(acme_home, "{name: local}")
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state, POOL, signs_in=SIGN_INS)
    return app.state.temporal


@pytest.fixture
async def runner(app: FastAPI) -> dict[str, str]:
    return await runner_headers(app, POOL)


async def _report(client: AsyncClient, runner: dict[str, str], *sessions: SessionNeed) -> None:
    needs = [WorkflowNeeds(workflow="standard", sessions=sessions).model_dump(mode="json")]
    url = f"/api/v1/runner/projects/{PROJECT}/version-needs"
    answer = await client.put(url, json={"version": BUILD_ID, "needs": needs}, headers=runner)
    assert answer.status_code == HTTPStatus.NO_CONTENT, answer.text


async def _pause(
    client: AsyncClient, runner: dict[str, str], option: HarnessOption = CLAUDE, until: datetime = UNTIL
) -> dict[str, Any]:
    body = {"until": until.isoformat(), "reason": "five_hour 91%", "label": str(option)}
    answer = await client.put(_path(option), json=body, headers=runner)
    assert answer.status_code == HTTPStatus.OK, answer.text
    return answer.json()


async def _waits_for_usage(client: AsyncClient) -> list[dict[str, Any]]:
    found = (await client.get(f"/api/v1/projects/{PROJECT}/problems")).json()
    return [problem for problem in found if problem["case"] == "usage_wait"]


async def _ask(client: AsyncClient, run_id: str, *harnesses: HarnessOption) -> None:
    """Give the run's slot back, then ask for one, naming what its next session can use."""
    await client.post(f"/api/v1/runs/{run_id}/slot", json={"ask": False})
    said = {"harnesses": [each.model_dump(mode="json") for each in harnesses]} if harnesses else {}
    asked = await client.post(f"/api/v1/runs/{run_id}/slot", json={"ask": True} | said)
    assert asked.status_code == HTTPStatus.OK, asked.text


async def _hold(client: AsyncClient, run_id: str, *harnesses: HarnessOption) -> dict[str, Any] | None:
    said = {"harnesses": json.dumps([each.model_dump(mode="json") for each in harnesses])} if harnesses else {}
    answer = await client.get(f"/api/v1/runs/{run_id}/pool-hold", params=said)
    assert answer.status_code == HTTPStatus.OK, answer.text
    return answer.json()["hold"]


@pytest.mark.usefixtures("temporal")
async def test_a_task_that_can_fall_back_starts_and_nothing_waits_for_usage(
    client: AsyncClient, app: FastAPI, runner: dict[str, str]
) -> None:
    await _report(client, runner, (CLAUDE, CODEX))
    await _pause(client, runner)

    (run,) = (await start_next(app.state, PROJECT)).started

    assert run.pool == POOL
    assert await _waits_for_usage(client) == []


async def test_a_task_on_the_paused_harness_waits_saying_so_until_a_person_resumes_it(
    client: AsyncClient, app: FastAPI, temporal: FakeTemporal, runner: dict[str, str]
) -> None:
    await _report(client, runner, (CLAUDE, CODEX), (CLAUDE,))
    await _pause(client, runner)
    # the first pass refuses each start and keeps the workflow `route` chose: what the tasks need is known from then on
    assert (await start_next(app.state, PROJECT)).started == []

    planned = (await client.get("/api/v1/scheduler/preview")).json()["tasks"]
    held = [task for task in planned if task["hold"] == Hold.POOL_PAUSED]
    (problem,) = await _waits_for_usage(client)

    assert held
    end = f"{UNTIL:%Y-%m-%d %H:%M} UTC"
    assert all("Claude Code" in task["detail"] and end in task["detail"] for task in held)
    assert datetime.fromisoformat(problem["paused_until"]) == UNTIL
    assert "Claude Code in pool `local`: five_hour 91%" in problem["error"]
    (pool,) = (await client.get(f"/api/v1/pools/{PROJECT}")).json()
    assert (pool["pause"], [each["harness"] for each in pool["harness_pauses"]]) == (None, [CLAUDE.key])

    headers = cookie_headers(await admin_cookie(app), "http://test")
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as person:
        assert (await person.delete(_path(CLAUDE))).status_code == HTTPStatus.NO_CONTENT

    assert temporal.started  # filled after the response
    assert await _waits_for_usage(client) == []
    async with app.state.sessions() as session:
        (entry,) = await session.scalars(select(AuditEntry).where(AuditEntry.action == "pool.harness_resume"))
    assert entry.detail == {"harness": CLAUDE.key, "label": "Claude Code"}


async def test_a_runner_only_moves_the_end_later_and_a_key_is_escaped_in_the_url(
    client: AsyncClient, app: FastAPI, runner: dict[str, str]
) -> None:
    first = await _pause(client, runner, BY_KEY)
    earlier = await _pause(client, runner, BY_KEY, UNTIL - timedelta(minutes=30))
    later = await _pause(client, runner, BY_KEY, UNTIL + timedelta(hours=1))

    assert first["pause"]["harness"] == BY_KEY.key
    assert (earlier["changed"], earlier["pause"]) == (False, first["pause"])
    assert datetime.fromisoformat(later["pause"]["paused_until"]) == UNTIL + timedelta(hours=1)
    assert later["pause"]["since"] == first["pause"]["since"]
    body = {"until": UNTIL.isoformat(), "reason": "r", "label": "l"}
    other = await client.put(_path(BY_KEY), json=body, headers=await runner_headers(app, "acme/other"))
    assert other.status_code == HTTPStatus.FORBIDDEN


async def test_a_run_going_on_waits_for_what_its_next_session_can_use_and_the_end_grants_it(
    client: AsyncClient,
    app: FastAPI,
    temporal: FakeTemporal,
    runner: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (run,) = (await start_next(app.state, PROJECT)).started  # nothing is known of its workflow: an older version's
    await client.post("/api/v1/scheduler/off")
    await _pause(client, runner)

    assert await _hold(client, run.run_id) is None  # a step that runs no agent, or an older worker
    assert await _hold(client, run.run_id, CLAUDE, CODEX) is None
    hold = await _hold(client, run.run_id, CLAUDE)
    assert hold is not None
    assert datetime.fromisoformat(hold["paused_until"]) == UNTIL
    await _ask(client, run.run_id)
    assert temporal.granted == [(run.workflow_id, POOL)]  # one that names nothing is granted

    await _ask(client, run.run_id, CLAUDE)
    assert len(temporal.granted) == 1
    paused = (await client.get(f"/api/v1/runs/{run.run_id}")).json()["paused"]
    assert (paused["cause"], paused["pool"], paused["harnesses"]) == ("usage_reserve", POOL, ["Claude Code"])
    assert len(await _waits_for_usage(client)) == 1

    beat = {"pool": POOL, "slots": 10, "free": 10, "harness_sign_ins": SIGN_INS}
    machine = runner["X-Fact-Machine-Id"]
    await connect_runner(app.state, POOL, machine=machine, signs_in=SIGN_INS)
    for module in ("pool_pauses", "routers.runner_heartbeat"):  # past the end, the runners still connected
        monkeypatch.setattr(f"fact.api.{module}.utcnow", lambda: datetime.now(UTC) + timedelta(seconds=30))
    await _end_in(app, seconds=10)
    await client.put("/api/v1/runner/heartbeat", json={"machine_id": machine, "pools": [beat]}, headers=runner)
    assert temporal.granted == [(run.workflow_id, POOL)] * 2


async def _end_in(app: FastAPI, *, seconds: int) -> None:
    """Have the harness's pause end `seconds` from now."""
    async with app.state.sessions() as session, session.begin():
        row = await session.get_one(HarnessPause, (POOL, CLAUDE.key))
        row.paused_until = datetime.now(UTC) + timedelta(seconds=seconds)


async def test_a_persons_start_during_the_pause_goes_on_and_a_restart_waits(
    client: AsyncClient, temporal: FakeTemporal, runner: dict[str, str]
) -> None:
    await client.post("/api/v1/scheduler/off")
    await _report(client, runner, (CLAUDE,))
    await _pause(client, runner)

    mine = (await client.post("/api/v1/runs", json={"task_key": "gh:acme/app#6"})).json()

    assert (mine["pool"], await _hold(client, mine["run_id"], CLAUDE)) == (POOL, None)
    await client.patch(f"/api/v1/runs/{mine['run_id']}", json={"status": "finished", "outcome": "stopped"})
    again = {"task_key": "gh:acme/app#6", "project": PROJECT, "restart_of": mine["run_id"]}
    restarted = (await client.post("/api/v1/runs", json=again)).json()
    assert temporal.granted == []
    assert await _hold(client, restarted["run_id"]) is not None  # it needs its whole workflow's harnesses
