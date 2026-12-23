"""A project's visibility: public only while GitHub says every repository is, private always; never an internal one."""

# ruff: noqa: F811 - fixtures imported from settings_env by name
from http import HTTPStatus

import httpx
import pytest
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.models import Project, Repository
from fastapi import FastAPI
from httpx import AsyncClient
from settings_env import HOME, FakeGitHub, github  # noqa: F401 - fixtures
from sqlalchemy import update


async def _set_visibility(client: AsyncClient, visibility: str) -> httpx.Response:
    return await client.put("/api/v1/projects/remote/visibility", json={"visibility": visibility})


@pytest.fixture
async def hosted(app: FastAPI) -> None:
    """Make `remote` a hosted factory's: the tests' environment is a dev one, where every project is internal."""
    async with app.state.sessions() as session:
        await session.execute(update(Project).where(Project.name == "remote").values(internal=False))
        await session.commit()


@pytest.mark.usefixtures("hosted")
async def test_a_project_is_public_only_while_every_repository_is(
    app: FastAPI, client: AsyncClient, github: FakeGitHub
) -> None:
    other = "Kahncode/unreadable"  # the App is not installed on it
    remote = (await client.get("/api/v1/projects/remote")).json()
    async with app.state.sessions() as session:
        session.add(Repository(project_id=remote["id"], full_name=other))
        await session.commit()

    refused = await _set_visibility(client, "public")
    github.installed.add(other)
    github.public = {HOME, other}
    made = await _set_visibility(client, "public")

    assert remote["visibility"] == "private"
    assert refused.status_code == HTTPStatus.CONFLICT
    assert HOME in refused.json()["detail"]
    assert other in refused.json()["detail"]
    assert made.status_code == HTTPStatus.OK, made.text
    assert made.json()["visibility"] == "public"
    assert (await client.get("/api/v1/projects/remote")).json()["visibility"] == "public"


def _unconfigured(_settings: object = None) -> None:
    msg = "GITHUB_APP_ID is not set"
    raise GitHubAppConfigError(msg)


@pytest.mark.usefixtures("hosted")
@pytest.mark.parametrize(
    ("cause", "reason"),
    [("not-installed", "not readable by the App"), ("app-not-configured", "the GitHub App is not configured")],
)
async def test_public_is_refused_naming_each_repository_the_app_cannot_read(
    client: AsyncClient, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, cause: str, reason: str
) -> None:
    github.public = {HOME}  # public on GitHub, but the App cannot read it
    github.installed.discard(HOME)
    if cause == "app-not-configured":
        monkeypatch.setattr(github_app, "shared_app", _unconfigured)

    answer = await _set_visibility(client, "public")

    assert answer.status_code == HTTPStatus.CONFLICT, answer.text
    assert reason in answer.json()["detail"]
    assert HOME in answer.json()["detail"]
    assert (await client.get("/api/v1/projects/remote")).json()["visibility"] == "private"


@pytest.mark.usefixtures("hosted")
async def test_making_a_project_private_always_succeeds(client: AsyncClient, github: FakeGitHub) -> None:
    github.public = {HOME}
    await _set_visibility(client, "public")
    github.public = set()  # made private on GitHub since: nothing checks it again

    still = (await client.get("/api/v1/projects/remote")).json()
    private = await _set_visibility(client, "private")

    assert still["visibility"] == "public"
    assert private.status_code == HTTPStatus.OK, private.text
    assert private.json()["visibility"] == "private"


async def test_an_internal_project_is_never_public(client: AsyncClient, github: FakeGitHub) -> None:
    github.public = {HOME}

    answer = await _set_visibility(client, "public")

    assert answer.status_code == HTTPStatus.CONFLICT
    assert (await client.get("/api/v1/projects/remote")).json()["visibility"] == "private"
