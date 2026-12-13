"""
A dry run's credentials (`fact.core.dry_run`): no GitHub token and no task write, whatever a step tries.

Its run token gets no GitHub token, `read` included, and writes no task; a pool token gets only the `read` that
refreshes the runner's repository cache. Project `fact` of the test settings names pool `docker` and repository
`Kahncode/fact`.
"""

from http import HTTPStatus

import pytest
from fact.core.github import app as github_app
from fact.core.models import Run
from fastapi import FastAPI
from httpx import AsyncClient
from runner_github_env import REPO, FakeApp, runner_headers
from test_run_scoped_routes import _run, _run_token, _token_url


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeApp:
    app = FakeApp()
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: app)
    return app


async def _dry_run(app: FastAPI, client: AsyncClient, workflow_id: str) -> str:
    run_id = await _run(client, workflow_id)
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        run.dry = True
        await session.commit()
    return run_id


@pytest.mark.parametrize("access", ["read", "write", "control", "merge"])
async def test_a_dry_runs_run_token_gets_no_github_token(
    app: FastAPI, client: AsyncClient, fake: FakeApp, access: str
) -> None:
    run_id = await _dry_run(app, client, "wf-dry")
    token = await _run_token(client, run_id, "wf-dry")

    refused = await client.post(_token_url(run_id), json={"access": access, "repositories": [REPO]}, headers=token)

    assert refused.status_code == HTTPStatus.FORBIDDEN
    assert "dry run" in refused.json()["detail"]
    assert fake.minted == []


async def test_a_pool_token_gets_only_a_read_token_for_a_dry_run(
    app: FastAPI, client: AsyncClient, fake: FakeApp
) -> None:
    run_id, own = await _dry_run(app, client, "wf-dry"), await runner_headers(app, "fact/docker")

    read = await client.post(_token_url(run_id), json={"access": "read", "repositories": [REPO]}, headers=own)
    write = await client.post(_token_url(run_id), json={"access": "write", "repositories": [REPO]}, headers=own)

    assert read.status_code == HTTPStatus.OK, read.text  # the runner's refresh of its repository cache
    assert write.status_code == HTTPStatus.FORBIDDEN
    assert fake.minted == [([REPO], {"contents": "read"})]


async def test_a_dry_runs_run_token_writes_no_task(app: FastAPI, client: AsyncClient) -> None:
    run_id = await _dry_run(app, client, "wf-dry")
    token = await _run_token(client, run_id, "wf-dry")

    async def status(url: str, body: dict[str, object] | None = None) -> int:
        return (await client.post(url, json=body, headers=token)).status_code

    labels = await status("/api/v1/tasks/fact:fact/x/labels", {"add": ["fact:needs-human"]})
    close = await status("/api/v1/tasks/fact:fact/x/close", {})
    hydrate = await status("/api/v1/tasks/gh:Kahncode/fact%233/hydrate")

    assert (labels, close, hydrate) == (HTTPStatus.FORBIDDEN,) * 3
