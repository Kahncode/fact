"""
Every route a runner calls passes its pool token, scoped to its own pool, and refuses a revoked one (401).

Another pool's token is refused (403) on each route about a run or a project; the runner's project list holds only
its pool's projects.

Project `fact` of the test settings runs on its own pool `docker` (`fact/docker`, its `.fact/project.yaml`);
`remote/docker` is another project's.
"""

from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any

import pytest
from fact.api.auth import pool_tokens
from fact.core.auth_models import PoolToken
from fastapi import FastAPI
from httpx import AsyncClient
from runner_github_env import EMPTY_VERSION
from sqlalchemy import select

T0 = datetime(2026, 1, 1, tzinfo=UTC)
STEP = {"stage_id": "implement", "executor": "agent", "attempt": 1, "queued_at": T0.isoformat()}
REFUSAL = {
    "project": "fact",
    "title": "refused",
    "body": "the sandbox does not build",
    "dedupe_key": "version_refused:fact:abc:dev",
}
Call = tuple[str, str, dict[str, Any] | None]  # method, path, JSON body
OWN, OTHER = "fact/docker", "remote/docker"


def _scoped(run_id: str, step_id: int) -> list[Call]:
    """Return the runner's calls about a run or a project of its pool, or about its pool."""
    log = f"/api/v1/artifacts/runs/{run_id}/s/output.log"
    return [
        ("POST", f"/api/v1/runs/{run_id}/steps", STEP),
        ("PATCH", f"/api/v1/steps/{step_id}", {"status": "running"}),
        ("GET", f"/api/v1/runs/{run_id}/handoff-note", None),
        ("PUT", log, None),
        ("POST", "/api/v1/artifact-urls", {"key": log.removeprefix("/api/v1/artifacts/"), "method": "PUT"}),
        ("POST", "/api/v1/artifact-writes", {"key": log.removeprefix("/api/v1/artifacts/")}),
        ("POST", f"/api/v1/runner/runs/{run_id}/github-token", {"access": "read", "repositories": ["Kahncode/fact"]}),
        ("PUT", "/api/v1/runner/heartbeat", {"machine_id": "pc", "pools": [{"pool": OWN, "slots": 1, "free": 1}]}),
        ("POST", "/api/v1/runner/notifications", REFUSAL),
        ("PUT", "/api/v1/runner/projects/fact/repositories", EMPTY_VERSION),
        ("PUT", "/api/v1/runner/projects/fact/version-needs", {"version": "abc+def", "needs": []}),
        ("POST", "/api/v1/runner/refusals/resolve", {"project": "fact"}),
        ("POST", "/api/v1/runner/projects/fact/route-holds/release", {"build_id": "abc+def"}),
    ]


def _unscoped() -> list[Call]:
    """Return the runner's calls naming no pool: its Temporal JWT, the App's identity, its projects, what it serves and fires."""
    return [
        ("POST", "/api/v1/runner/temporal-token", None),
        ("GET", "/api/v1/runner/github-identity", None),
        ("GET", "/api/v1/runner/projects", None),
        ("GET", "/api/v1/runner/active-runs", None),
        ("POST", "/api/v1/runner/upgrade/served", {"factory_sha": "a" * 40}),
        ("POST", "/api/v1/tasks/fact:fact/nightly/fire", None),
    ]


async def _runner(app: FastAPI, pool: str) -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "pc")).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "pc"}


@pytest.fixture
async def run_and_step(client: AsyncClient) -> tuple[str, int]:
    body = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "task"}
    run_id = (await client.post("/api/v1/run-records", json=body)).json()["id"]
    step = await client.post(f"/api/v1/runs/{run_id}/steps", json=STEP)
    return run_id, step.json()["id"]


async def _send(client: AsyncClient, call: Call, headers: dict[str, str]) -> int:
    method, path, body = call
    content = b"log" if body is None and method == "PUT" else None
    response = await client.request(method, path, json=body, content=content, headers=headers)
    return response.status_code


async def test_another_pools_token_is_refused_on_each_route_about_a_run_or_project(
    app: FastAPI, client: AsyncClient, run_and_step: tuple[str, int]
) -> None:
    other = await _runner(app, OTHER)
    answered = {(c[0], c[1]): await _send(client, c, other) for c in _scoped(*run_and_step)}
    assert answered == dict.fromkeys(answered, HTTPStatus.FORBIDDEN)
    listed = await client.get("/api/v1/runner/projects", headers=other)
    assert [p["name"] for p in listed.json()] == ["remote"]  # none but its own pool's
    assert (await client.get("/api/v1/runner/active-runs", headers=other)).json() == {"active": 0}


async def test_a_runner_reads_the_handoff_note_of_its_projects_runs(
    app: FastAPI, client: AsyncClient, run_and_step: tuple[str, int]
) -> None:
    run_id, _ = run_and_step
    own, url = await _runner(app, OWN), f"/api/v1/runs/{run_id}/handoff-note"
    assert (await client.get(url, headers=own)).json() == {"note": None}
    await client.patch(f"/api/v1/runs/{run_id}", json={"handoff_note": "## Handoff"})
    assert (await client.get(url, headers=own)).json() == {"note": "## Handoff"}


async def test_a_revoked_token_is_refused_on_every_route_the_runner_calls(
    app: FastAPI, client: AsyncClient, run_and_step: tuple[str, int]
) -> None:
    own = await _runner(app, OWN)
    async with app.state.sessions() as session:
        (row,) = await session.scalars(select(PoolToken))
    assert (await client.delete(f"/api/v1/pools/fact/docker/tokens/{row.id}")).status_code == HTTPStatus.NO_CONTENT
    calls = [*_scoped(*run_and_step), *_unscoped()]
    answered = {(c[0], c[1]): await _send(client, c, own) for c in calls}
    assert answered == dict.fromkeys(answered, HTTPStatus.UNAUTHORIZED)


async def test_a_runner_lists_its_pools_projects_and_active_runs_and_notifies_a_refusal_once(
    app: FastAPI,
    client: AsyncClient,
    run_and_step: tuple[str, int],  # noqa: ARG001 - an active run of its pool
) -> None:
    own = await _runner(app, OWN)
    listed = await client.get("/api/v1/runner/projects", headers=own)
    assert [p["name"] for p in listed.json()] == ["fact"]
    assert (await client.get("/api/v1/runner/active-runs", headers=own)).json() == {"active": 1}
    url = "/api/v1/runner/notifications"
    assert (await client.post(url, json=REFUSAL, headers=own)).status_code == HTTPStatus.NO_CONTENT
    assert (await client.post(url, json=REFUSAL, headers=own)).status_code == HTTPStatus.NO_CONTENT  # once per key
    foreign_key = {**REFUSAL, "dedupe_key": "gate_waiting:x"}
    assert (await client.post(url, json=foreign_key, headers=own)).status_code == HTTPStatus.BAD_REQUEST
    errors = (await client.get("/api/v1/notifications", params={"notification_type": "error"})).json()["items"]
    assert [(n["dedupe_key"], n["body"]) for n in errors] == [(REFUSAL["dedupe_key"], REFUSAL["body"])]


async def test_a_runner_records_its_projects_versions_and_resolves_their_refusals_never_anothers(
    app: FastAPI, client: AsyncClient
) -> None:
    """It serves its pools' projects' versions: their repositories and refusals are its to record and resolve."""
    own = await _runner(app, OWN)
    await client.post("/api/v1/runner/notifications", json=REFUSAL, headers=own)
    version = {**EMPTY_VERSION, "repositories": [{"full_name": "Kahncode/fact", "role": "factory"}]}

    recorded = await client.put("/api/v1/runner/projects/fact/repositories", json=version, headers=own)
    resolved = await client.post("/api/v1/runner/refusals/resolve", json={"project": "fact"}, headers=own)

    assert recorded.status_code == HTTPStatus.OK, recorded.text
    assert resolved.status_code == HTTPStatus.NO_CONTENT
    open_errors = (await client.get("/api/v1/notifications", params={"notification_type": "error"})).json()
    assert open_errors["items"] == []  # resolved
    remote = "/api/v1/runner/projects/remote/repositories"
    assert (await client.put(remote, json=version, headers=own)).status_code == HTTPStatus.FORBIDDEN
    machine_key = {"dedupe_key": "machine_refused:runner:pc:git"}
    refused = await client.post("/api/v1/runner/refusals/resolve", json=machine_key, headers=own)
    assert refused.status_code == HTTPStatus.BAD_REQUEST


@pytest.mark.parametrize("missing", ["base", "scorers", "config_version", "chat_choices"])
async def test_a_versions_report_lacking_a_field_is_refused(app: FastAPI, client: AsyncClient, missing: str) -> None:
    version = {name: value for name, value in EMPTY_VERSION.items() if name != missing}
    url = "/api/v1/runner/projects/fact/repositories"

    refused = await client.put(url, json=version, headers=await _runner(app, OWN))

    assert refused.status_code == HTTPStatus.UNPROCESSABLE_ENTITY, refused.text


async def _factory_held(client: AsyncClient) -> list[str]:
    problems = (await client.get("/api/v1/projects/fact/problems")).json()
    return [p["dedupe_key"] for p in problems if p["case"] == "factory_held"]


async def test_a_runner_notifies_and_resolves_a_factory_refusal_of_its_project_only(
    app: FastAPI, client: AsyncClient
) -> None:
    """A `fact` range or a shared home is the factory's to fix: addressed to it, naming the project, which it holds."""
    own, other = await _runner(app, OWN), await _runner(app, OTHER)
    key = "factory_refused:fact_version:~9.0"
    refusal = {"class": "factory", "machine_id": "pc", "project": "fact"}
    body = {"title": "Project fact needs fact `~9.0`", "body": "no", "dedupe_key": key, "refusal": refusal}
    url, resolve = "/api/v1/runner/notifications", "/api/v1/runner/refusals/resolve"

    nameless = {**body, "refusal": {**refusal, "project": None}}
    assert (await client.post(url, json=nameless, headers=own)).status_code == HTTPStatus.FORBIDDEN
    assert (await client.post(url, json=body, headers=other)).status_code == HTTPStatus.FORBIDDEN
    assert (await client.post(url, json=body, headers=own)).status_code == HTTPStatus.NO_CONTENT
    assert await _factory_held(client) == [key]
    assert (await client.post(resolve, json={"dedupe_key": key}, headers=other)).status_code == HTTPStatus.FORBIDDEN
    assert (await client.post(resolve, json={"dedupe_key": key}, headers=own)).status_code == HTTPStatus.NO_CONTENT
    assert await _factory_held(client) == []

    await client.post(url, json=body, headers=own)  # again, then a version of the project loads
    assert (await client.post(resolve, json={"project": "fact"}, headers=own)).status_code == HTTPStatus.NO_CONTENT
    open_errors = (await client.get("/api/v1/notifications", params={"notification_type": "error"})).json()
    assert open_errors["items"] == []


async def test_the_factorys_own_credential_serves_no_pool(client: AsyncClient) -> None:
    """The factory's credential is never a runner credential: each route about the pools a runner serves refuses it."""
    heartbeat = (
        "PUT",
        "/api/v1/runner/heartbeat",
        {"machine_id": "pc", "pools": [{"pool": OWN, "slots": 1, "free": 1}]},
    )
    calls = [c for c in _unscoped() if c[1] != "/api/v1/runner/github-identity"]
    calls += [heartbeat, ("POST", "/api/v1/runner/notifications", REFUSAL), ("DELETE", "/api/v1/runner/token", None)]
    answered = {(c[0], c[1]): await _send(client, c, {}) for c in calls}  # the client's own: the factory's token
    assert answered == dict.fromkeys(answered, HTTPStatus.FORBIDDEN)
