"""
Presigned artifact URLs (`docs/spec/secrets.md`, Credentials stay where they belong).

They are issued for a runner's own pool's runs only, and on the local store the URL alone is the credential, for its
one method and key.

Project `fact` of the test settings names pool `docker` in its `.fact/project.yaml`.
"""

from collections.abc import AsyncIterator
from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

MACHINE = {"X-Fact-Machine-Id": "machine-1"}


@pytest.fixture
async def anonymous(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """No credential at all: what a presigned URL is sent with."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _runner(app: FastAPI, pool: str) -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "test")).token
    return {"Authorization": f"Bearer {token}", **MACHINE}


async def _run(client: AsyncClient) -> str:
    body = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "task"}
    return (await client.post("/api/v1/run-records", json=body)).json()["id"]


async def test_a_runner_uploads_and_reads_its_runs_artifact_with_the_url_alone(
    app: FastAPI, client: AsyncClient, anonymous: AsyncClient
) -> None:
    runner = await _runner(app, "fact/docker")
    key = f"runs/{await _run(client)}/implement/1/transcript.jsonl"
    put = await client.post("/api/v1/artifact-urls", json={"key": key, "method": "PUT"}, headers=runner)
    assert put.status_code == HTTPStatus.OK, put.text
    url = put.json()["url"]
    assert (await anonymous.put(url, content=b'{"type": "result"}\n')).status_code == HTTPStatus.NO_CONTENT
    get = await client.post("/api/v1/artifact-urls", json={"key": key, "method": "GET"}, headers=runner)
    assert (await anonymous.get(get.json()["url"])).content == b'{"type": "result"}\n'
    assert (await client.get(f"/api/v1/artifacts/{key}")).content == b'{"type": "result"}\n'  # what the UI reads

    assert (await anonymous.get(url)).status_code == HTTPStatus.UNAUTHORIZED  # signed for PUT only
    other_key = url.replace("transcript.jsonl", "output.log")
    assert (await anonymous.put(other_key, content=b"x")).status_code == HTTPStatus.UNAUTHORIZED
    tampered = url.replace("expires=", "expires=9")
    assert (await anonymous.put(tampered, content=b"x")).status_code == HTTPStatus.UNAUTHORIZED


async def test_no_url_is_issued_for_another_pools_run_or_outside_runs(app: FastAPI, client: AsyncClient) -> None:
    other = await _runner(app, "_factory/local")
    key = f"runs/{await _run(client)}/implement/1/output.log"
    for method in ("PUT", "GET"):
        refused = await client.post("/api/v1/artifact-urls", json={"key": key, "method": method}, headers=other)
        assert refused.status_code == HTTPStatus.FORBIDDEN
    own = await _runner(app, "fact/docker")
    outside = await client.post("/api/v1/artifact-urls", json={"key": "elsewhere/x.log", "method": "PUT"}, headers=own)
    assert outside.status_code == HTTPStatus.FORBIDDEN
    escape = await client.post("/api/v1/artifact-urls", json={"key": "runs/../x", "method": "PUT"}, headers=own)
    assert escape.status_code == HTTPStatus.BAD_REQUEST


async def test_a_runner_saying_it_uploaded_a_live_output_wakes_its_streams(app: FastAPI, client: AsyncClient) -> None:
    """On S3 the API never sees a presigned upload: the runner's word wakes the streams reading the file at once."""
    run_id = await _run(client)
    step = f"runs/{run_id}/implement/1"
    key = f"{step}/events.jsonl"
    own, other = await _runner(app, "fact/docker"), await _runner(app, "_factory/local")
    with app.state.broker.watch(key) as woken:
        said = await client.post("/api/v1/artifact-writes", json={"key": key}, headers=own)
        assert (said.status_code, said.json()) == (HTTPStatus.OK, {"followed": True}), said.text
        assert woken.is_set()
        woken.clear()
        for name, followed in ((f"{step}/output.log", True), (f"runs/{run_id}/implement/2/output.log", False)):
            answer = await client.post("/api/v1/artifact-writes", json={"key": name}, headers=own)
            assert answer.json() == {"followed": followed}, name  # by step attempt, whichever of its outputs is read
        assert not woken.is_set()
        refused = await client.post("/api/v1/artifact-writes", json={"key": key}, headers=other)
        assert refused.status_code == HTTPStatus.FORBIDDEN
        not_live = f"{step}/answer.json"
        bad = await client.post("/api/v1/artifact-writes", json={"key": not_live}, headers=own)
        assert bad.status_code == HTTPStatus.BAD_REQUEST
        assert not woken.is_set()
    after = await client.post("/api/v1/artifact-writes", json={"key": key}, headers=own)
    assert after.json() == {"followed": False}  # its reader left
