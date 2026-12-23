"""
A breaking upgrade of the hosted factory: the deploy prepares it, every open run stops, and their tasks start again.

acme's ready issues start through `start_next` on a Temporal fake whose handles record each cancel and termination;
no worker runs, so a run ends when the test records it. The deploy calls with a GitHub OIDC token signed here with a
test key, served as GitHub's JWKS; the control worker with `fact dev`'s token, the service. Times past a limit are
written back into the database rather than waited for.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.github.oidc import ISSUER, GitHubOidcVerifier
from fact.core.models import Run
from fact.core.scheduler import Hold
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.version_models import BreakingUpgrade, UpgradeRestart
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_github import FakeApp
from scheduler_env import FakeHandle, FakeTemporal, connect_runner, write_config
from sqlalchemy import select, update
from task_repo import PROJECT

URL = "/api/v1/upgrade/breaking"
OLD, NEW = "a" * 40, "b" * 40
DEPLOY_CLAIMS = {"repository": "Kahncode/fact", "ref": "refs/heads/main", "environment": "production"}


class Handle(FakeHandle):
    async def cancel(self, *, reason: str) -> None:
        self.temporal.cancelled.append((self.workflow_id, reason))  # type: ignore[attr-defined]

    async def terminate(self, *, reason: str) -> None:
        self.temporal.terminated.append((self.workflow_id, reason))  # type: ignore[attr-defined]


class Temporal(FakeTemporal):
    def __init__(self) -> None:
        super().__init__()
        self.cancelled: list[tuple[str, str]] = []
        self.terminated: list[tuple[str, str]] = []

    def get_workflow_handle(self, workflow_id: str) -> Handle:
        return Handle(self, workflow_id)


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout, pool_cap=3)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp, key: rsa.RSAPrivateKey) -> Temporal:
    """Acme's issues synced, a runner with free slots, GitHub's JWKS, and the API on OLD."""
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = Temporal()
    await connect_runner(app.state)
    jwk = {**jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True), "kid": "gh", "alg": "RS256"}
    jwks = httpx.MockTransport(lambda _request: httpx.Response(200, json={"keys": [jwk]}))
    app.state.auth.github_oidc = GitHubOidcVerifier("fact", transport=jwks)
    app.state.factory_version = (OLD, "0.0.0")
    return app.state.temporal


def deploy(key: rsa.RSAPrivateKey, **claims: Any) -> dict[str, str]:  # noqa: ANN401
    """Return the deploy job's OIDC token as its Bearer credential; `claims` change what it says of the job."""
    now = datetime.now(UTC)
    body = {
        "iss": ISSUER,
        "aud": "fact",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
        "job_workflow_ref": "Kahncode/fact/.github/workflows/ci.yaml@refs/heads/main",
        "run_id": "9001",
        **DEPLOY_CLAIMS,
        **claims,
    }
    return {"Authorization": f"Bearer {jwt.encode(body, key, algorithm='RS256', headers={'kid': 'gh'})}"}


async def _prepare(client: AsyncClient, key: rsa.RSAPrivateKey) -> dict:
    body = {"factory_sha": NEW, "reasons": ["API_COMPAT 3 -> 4"]}
    response = await client.post(URL, json=body, headers=deploy(key))
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


async def _read(client: AsyncClient, key: rsa.RSAPrivateKey) -> dict:
    response = await client.get(URL, headers=deploy(key))
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


async def _served(client: AsyncClient, sha: str) -> None:
    response = await client.post(f"{URL}/served", json={"factory_sha": sha})
    assert response.status_code == HTTPStatus.OK, response.text


async def _end(client: AsyncClient, run_id: str, outcome: str) -> None:
    ended = {"status": "finished", "outcome": outcome, "ended_at": datetime.now(UTC).isoformat()}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=ended)).status_code == HTTPStatus.OK


async def _start(app: FastAPI, count: int) -> list[str]:
    """Start `count` of acme's ready tasks; return their run ids."""
    return [(await start_next(app.state, PROJECT)).started[0].run_id for _ in range(count)]


async def _run(app: FastAPI, run_id: str) -> Run:
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return run


def _task_of(workflow_id: str) -> str:
    """`run-gh-acme-app-5-2` (the task's second run) -> `gh-acme-app-5`."""
    return workflow_id.removeprefix("run-").rpartition("-")[0]


async def _set(app: FastAPI, statement: Any) -> None:  # noqa: ANN401
    async with app.state.sessions() as session:
        await session.execute(statement)
        await session.commit()


async def test_every_run_stops_nothing_starts_and_the_tasks_start_again_once_the_new_version_is_served(
    client: AsyncClient, app: FastAPI, temporal: Temporal, key: rsa.RSAPrivateKey
) -> None:
    stops, ignores, merges = runs = await _start(app, 3)
    stops_run, ignores_run = await _run(app, stops), await _run(app, ignores)

    state = await _prepare(client, key)

    assert (state["open"], state["open_runs"]) == (True, 3)
    workflows = [(await _run(app, run_id)).workflow_id for run_id in runs]
    assert sorted(temporal.cancelled) == sorted((w, "breaking upgrade") for w in workflows)  # gracefully, each
    held = await start_next(app.state, PROJECT)
    assert (held.hold, held.started, held.granted) == (Hold.UPGRADING, [], [])
    refused = await client.post("/api/v1/runs", json={"task_key": stops_run.task_key})
    assert refused.status_code == HTTPStatus.CONFLICT
    assert "fact is upgrading to bbbbbbbbbbbb" in refused.json()["detail"]
    assert (await client.get("/api/v1/auth/session")).json()["upgrade"]["factory_sha"] == NEW  # every page's banner

    await _end(client, stops, "stopped")
    await _end(client, merges, "succeeded")  # ended another way meanwhile: not started again
    await _set(app, update(UpgradeRestart).values(stop_at=datetime.now(UTC) - timedelta(minutes=11)))
    state = await _read(client, key)  # the deploy's wait terminates the run past the stop limit, with no worker
    assert temporal.terminated == [(ignores_run.workflow_id, "breaking upgrade")]
    assert state["open_runs"] == 0
    before = list(temporal.started)

    await _served(client, OLD)  # the old control worker: nothing is carried out
    assert temporal.started == before
    app.state.factory_version = (NEW, "0.0.1")  # the new API is in place, and its control worker serves it
    await _served(client, NEW)

    restarted = [_task_of(workflow) for workflow in temporal.started if workflow not in before]
    assert restarted[:2] == [_task_of(r.workflow_id) for r in (stops_run, ignores_run)]  # then the pool fills
    async with app.state.sessions() as session:
        notes = {row.run_id: row.note for row in await session.scalars(select(UpgradeRestart))}
    assert notes == {stops: None, ignores: None, merges: "ended succeeded"}  # that one is not the upgrade's to start
    assert (await _read(client, key))["open"] is False
    assert (await client.get("/api/v1/auth/session")).json()["upgrade"] is None


async def test_a_withdrawn_upgrade_starts_the_tasks_again_on_the_version_still_running(
    client: AsyncClient, app: FastAPI, temporal: Temporal, key: rsa.RSAPrivateKey
) -> None:
    (run_id,) = await _start(app, 1)
    await _prepare(client, key)
    await _end(client, run_id, "stopped")
    before = len(temporal.started)

    withdrawn = await client.delete(URL, headers=deploy(key))

    assert withdrawn.status_code == HTTPStatus.OK, withdrawn.text
    assert (withdrawn.json()["open"], withdrawn.json()["upgrade"]["outcome"]) == (False, "withdrawn")
    assert len(temporal.started) > before  # its task, then the pools filling again


async def test_an_upgrade_nobody_finishes_withdraws_itself_after_an_hour(
    client: AsyncClient, app: FastAPI, temporal: Temporal, key: rsa.RSAPrivateKey
) -> None:
    (run_id,) = await _start(app, 1)
    await _prepare(client, key)
    await _end(client, run_id, "stopped")
    await _set(app, update(BreakingUpgrade).values(prepared_at=datetime.now(UTC) - timedelta(hours=1)))

    assert (await client.get("/api/v1/auth/session")).json()["upgrade"] is None  # no longer held, whoever calls
    before = len(temporal.started)
    await _served(client, OLD)  # the control worker's next check

    assert (await _read(client, key))["upgrade"]["outcome"] == "expired"
    assert len(temporal.started) > before


async def test_a_persons_halt_stays_and_holds_the_restarts_until_released(
    client: AsyncClient, app: FastAPI, temporal: Temporal, key: rsa.RSAPrivateKey
) -> None:
    (run_id,) = await _start(app, 1)
    await _prepare(client, key)
    assert (await client.put("/api/v1/admin/halt", json={"reason": "a bad release"})).status_code == HTTPStatus.OK
    await _end(client, run_id, "stopped")
    app.state.factory_version = (NEW, "0.0.1")
    before = len(temporal.started)

    await _served(client, NEW)

    assert (await client.get("/api/v1/admin/halt")).json()["reason"] == "a bad release"
    assert len(temporal.started) == before  # halted: the task waits for the release
    released = await client.request("DELETE", "/api/v1/admin/halt", json={"reason": "fixed"})
    assert released.status_code == HTTPStatus.NO_CONTENT
    await _served(client, NEW)
    assert (await _read(client, key))["pending_restarts"] == 0
    assert len(temporal.started) > before


@pytest.mark.parametrize(
    "claims",
    [
        {"repository": "someone/fork"},
        {"ref": "refs/heads/feature"},
        {"environment": "staging"},
        {"environment": None},
    ],
)
@pytest.mark.usefixtures("temporal")
async def test_the_deploy_routes_refuse_another_repository_ref_or_environment(
    client: AsyncClient, key: rsa.RSAPrivateKey, claims: dict[str, str | None]
) -> None:
    headers = deploy(key, **claims)
    for response in [await client.get(URL, headers=headers), await client.delete(URL, headers=headers)]:
        assert response.status_code == HTTPStatus.FORBIDDEN, response.text


@pytest.mark.usefixtures("temporal")
async def test_the_deploy_routes_refuse_every_other_credential(client: AsyncClient) -> None:
    body = {"factory_sha": NEW, "reasons": ["API_COMPAT 3 -> 4"]}
    assert (await client.post(URL, json=body)).status_code == HTTPStatus.FORBIDDEN  # the service token
    anonymous = await client.get(URL, headers={"Authorization": ""})
    assert anonymous.status_code == HTTPStatus.UNAUTHORIZED


async def test_the_cloud_upgrade_leaves_the_breaking_upgrades_runs_alone(
    client: AsyncClient, app: FastAPI, temporal: Temporal, key: rsa.RSAPrivateKey
) -> None:
    """Its start would be refused while held, and recorded done: the task would never start again."""
    (run_id,) = await _start(app, 1)
    await _prepare(client, key)

    assert (await client.get("/api/v1/upgrade/runs")).json()["runs"] == []
    patched = await client.patch(f"/api/v1/upgrade/runs/{run_id}/restart", json={"done": True, "note": "refused"})
    assert patched.json()["done_at"] is None, patched.text
    await client.delete(URL, headers=deploy(key))
    assert (await client.get("/api/v1/upgrade/runs")).json()["runs"] == []  # still the breaking upgrade's
    assert temporal.cancelled
