"""
A `push` delivery records the head of a project's home default branch, or of the repository base its runner reported.

The project registry the worker reads (`GET /api/v1/projects`) answers them as `config_pushes`, null with webhooks off.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fact.api.auth.webhook import signature
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import REPO
from runner_github_env import runner_headers

SECRET = "webhook-secret-for-tests"  # noqa: S105
BASE = "acme/shared"
HOME_SHA, OTHER_SHA, BASE_SHA = "a" * 40, "b" * 40, "c" * 40


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setenv("FACT_GITHUB_WEBHOOKS", "true")
    monkeypatch.setenv("FACT_GITHUB_WEBHOOK_SECRET", SECRET)
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def github_client(app: FastAPI) -> Iterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _push(http: AsyncClient, delivery: str, repo: str, ref: str, sha: str, **extra: Any) -> None:  # noqa: ANN401
    payload = {
        "ref": ref,
        "after": sha,
        "head_commit": {"id": sha},
        "repository": {"full_name": repo, "default_branch": "main"},
        **extra,
    }
    body = json.dumps(payload).encode()
    headers = {
        "X-GitHub-Event": "push",
        "X-GitHub-Delivery": delivery,
        "X-Hub-Signature-256": signature(SECRET, body),
        "Content-Type": "application/json",
    }
    response = await http.post("/api/v1/github/webhook", content=body, headers=headers)
    response.raise_for_status()


async def _pushes(client: AsyncClient) -> dict[str, Any] | None:
    listed = (await client.get("/api/v1/projects")).json()
    return next(p for p in listed if p["name"] == PROJECT)["config_pushes"]


async def test_a_push_to_the_home_default_branch_is_recorded_and_another_branch_is_not(
    client: AsyncClient, github_client: AsyncClient
) -> None:
    assert (await _pushes(client))["home_sha"] is None

    await _push(github_client, "d-1", REPO, "refs/heads/main", HOME_SHA)
    await _push(github_client, "d-2", REPO, "refs/heads/fact/gh-1", OTHER_SHA)
    await _push(github_client, "d-3", REPO, "refs/heads/main", "0" * 40, deleted=True, head_commit=None)

    pushes = await _pushes(client)
    assert pushes is not None
    assert pushes["home_sha"] == HOME_SHA
    assert pushes["home_pushed_at"] is not None


async def test_a_push_to_the_reported_base_ref_is_recorded_until_the_base_changes(
    app: FastAPI, client: AsyncClient, github_client: AsyncClient
) -> None:
    runner = await runner_headers(app, f"{PROJECT}/local")
    await _push(github_client, "d-1", BASE, "refs/heads/v1", OTHER_SHA)  # not its base yet: nothing
    body = {"repositories": [], "base": {"repo": BASE, "ref": "v1"}}
    (await client.put(f"/api/v1/runner/projects/{PROJECT}/repositories", json=body, headers=runner)).raise_for_status()

    await _push(github_client, "d-2", BASE, "refs/heads/main", OTHER_SHA)  # another ref of the base
    await _push(github_client, "d-3", BASE, "refs/tags/v1", BASE_SHA)
    pushes = await _pushes(client)
    assert pushes is not None
    assert (pushes["base_repo"], pushes["base_ref"], pushes["base_sha"]) == (BASE, "v1", BASE_SHA)
    assert pushes["home_sha"] is None  # the base's default branch is not the home's

    (
        await client.put(f"/api/v1/runner/projects/{PROJECT}/repositories", json={"repositories": []}, headers=runner)
    ).raise_for_status()
    assert (await _pushes(client))["base_sha"] == BASE_SHA  # a body naming no base leaves it as it was
    body = {"repositories": [], "base": None}
    (await client.put(f"/api/v1/runner/projects/{PROJECT}/repositories", json=body, headers=runner)).raise_for_status()
    pushes = await _pushes(client)
    assert pushes is not None
    assert (pushes["base_repo"], pushes["base_sha"]) == (None, None)


async def test_no_pushes_are_answered_while_webhooks_are_off(app: FastAPI, client: AsyncClient) -> None:
    app.state.settings = app.state.settings.model_copy(update={"github_webhooks": False})
    assert await _pushes(client) is None
