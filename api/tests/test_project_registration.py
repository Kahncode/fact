"""Registering a project needs `admin` on its home; a factory admin registers on any and sees every repository."""

# ruff: noqa: F811 - fixtures imported from onboarding_env by name
from http import HTTPStatus

import pytest
from fact.api import organizations
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from onboarding_env import HOME, NAME, FakeHome, github, temporal  # noqa: F401 - fixtures
from people import cookie_headers, person


async def _as(app: FastAPI, cookie: str) -> AsyncClient:
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=transport, base_url="http://test", headers=cookie_headers(cookie, "http://test"))


@pytest.mark.usefixtures("temporal")
@pytest.mark.parametrize(
    ("permission", "status"),
    [("admin", HTTPStatus.CREATED), ("write", HTTPStatus.FORBIDDEN), (None, HTTPStatus.FORBIDDEN)],
)
async def test_registering_needs_admin_on_the_home(
    app: FastAPI, github: FakeHome, permission: str | None, status: HTTPStatus
) -> None:
    if permission is not None:
        github.permissions["ada"] = permission
    async with await _as(app, await person(app, "ada", login="ada")) as ada:
        created = await ada.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert created.status_code == status, created.text


@pytest.mark.usefixtures("temporal")
async def test_the_registrant_reads_lists_and_abandons_their_private_onboarding_project(
    app: FastAPI, github: FakeHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(organizations, "new_project_organization", lambda _s, _p: DEFAULT_ORGANIZATION)  # hosted
    github.permissions["ada"] = "admin"
    async with await _as(app, await person(app, "ada", login="ada")) as ada:
        created = await ada.post("/api/v1/projects", json={"name": NAME, "home": HOME})
        read = await ada.get(f"/api/v1/projects/{NAME}")
        onboarding = await ada.get(f"/api/v1/projects/{NAME}/onboarding")
        listed = await ada.get("/api/v1/projects")
        abandoned = await ada.request("DELETE", f"/api/v1/projects/{NAME}", json={"name": NAME})
    assert created.json()["access"] == "admin"
    assert read.status_code == HTTPStatus.OK, read.text
    assert onboarding.status_code == HTTPStatus.OK, onboarding.text
    assert NAME in [p["name"] for p in listed.json()]
    assert abandoned.status_code == HTTPStatus.NO_CONTENT, abandoned.text


@pytest.mark.usefixtures("temporal")
async def test_a_factory_admin_registers_on_any_home_and_sees_every_repository(app: FastAPI, github: FakeHome) -> None:
    async with await _as(app, await person(app, "root", factory_admin=True)) as root:
        listed = await root.get("/api/v1/github/repositories")
        created = await root.post("/api/v1/projects", json={"name": NAME, "home": HOME})
    assert [r["full_name"] for r in listed.json()["repositories"]] == [HOME, "acme/other"]
    assert created.status_code == HTTPStatus.CREATED, created.text
    assert github.permissions == {}  # never asked


@pytest.mark.usefixtures("temporal")
async def test_a_factory_admin_lists_the_project_they_registered_on_a_home_they_admin(
    app: FastAPI, github: FakeHome, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(organizations, "new_project_organization", lambda _s, _p: DEFAULT_ORGANIZATION)  # hosted
    github.permissions["root"] = "admin"
    async with await _as(app, await person(app, "root", login="root", factory_admin=True)) as root:
        await root.post("/api/v1/projects", json={"name": NAME, "home": HOME})
        listed = await root.get("/api/v1/projects")
    assert NAME in [p["name"] for p in listed.json()]


async def test_a_person_sees_only_the_repositories_they_admin(app: FastAPI, github: FakeHome) -> None:
    github.permissions["ada"] = "admin"
    async with await _as(app, await person(app, "ada", login="ada")) as ada:
        listed = await ada.get("/api/v1/github/repositories")
    assert [r["full_name"] for r in listed.json()["repositories"]] == [HOME]
