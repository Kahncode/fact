"""`fact runner join` asks which secrets a project needs on its runner: names only, for the projects of its pools."""

from http import HTTPStatus

import pytest
from fact.api.auth import pool_tokens
from fact.api.routers import runner_projects
from fact.api.routers.project_settings import ProjectWorkflows
from fastapi import FastAPI
from httpx import AsyncClient


async def _runner(app: FastAPI, pool: str) -> dict[str, str]:
    async with app.state.sessions() as session:
        token = (await pool_tokens.create(session, pool, "test")).token
    return {"Authorization": f"Bearer {token}", "X-Fact-Machine-Id": "machine-1"}


@pytest.mark.parametrize(
    ("workflows", "secrets"),
    [
        (ProjectWorkflows(secrets=["CODEX_API_KEY"]), ["CODEX_API_KEY"]),
        (ProjectWorkflows(), ["CLAUDE_CODE_OAUTH_TOKEN"]),  # no workflow of its own: fact's stock ones
        (ProjectWorkflows(error="no .fact yet"), ["CLAUDE_CODE_OAUTH_TOKEN"]),
    ],
)
async def test_a_runner_reads_the_secret_names_its_pools_project_needs(
    app: FastAPI,
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    workflows: ProjectWorkflows,
    secrets: list[str],
) -> None:
    async def read(*_: object) -> ProjectWorkflows:
        return workflows

    monkeypatch.setattr(runner_projects, "get_project_workflows", read)
    url = "/api/v1/runner/projects/fact/secrets"

    response = await client.get(url, headers=await _runner(app, "fact/docker"))
    other = await client.get(url, headers=await _runner(app, "acme/docker"))

    assert (response.status_code, response.json()) == (HTTPStatus.OK, {"secrets": secrets})
    assert other.status_code == HTTPStatus.FORBIDDEN
