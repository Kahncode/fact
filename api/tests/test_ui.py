"""The API serves the built UI (`web/dist`) for paths no route answers, and the API stays as it was."""

from collections.abc import AsyncIterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.app import create_app
from fact.core.local_auth import auth_headers
from fact.core.settings import Settings
from httpx import ASGITransport, AsyncClient
from project_homes import register_homes

INDEX = "<!doctype html><title>fact</title>"


async def _client(settings: Settings, dist: Path) -> AsyncIterator[AsyncClient]:
    app = create_app(settings, ui_dist=dist)
    async with app.router.lifespan_context(app):
        await register_homes(settings, app.state.sessions)
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test", headers=auth_headers(settings)) as c:
            yield c


@pytest.fixture
async def built(settings: Settings, tmp_path: Path) -> AsyncIterator[AsyncClient]:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(INDEX, encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (dist / "sw.js").write_text("self", encoding="utf-8")
    (dist / "manifest.webmanifest").write_text("{}", encoding="utf-8")
    async for client in _client(settings, dist):
        yield client


@pytest.mark.parametrize(
    "path",
    ["/", "/index.html", "/runs/run-1", "/projects/fact/tasks", "/projects/fact/tasks/gh%3AKahncode%2Ffact%23994"],
)
async def test_ui_paths_get_index_html(built: AsyncClient, path: str) -> None:
    response = await built.get(path)
    assert response.status_code == HTTPStatus.OK
    assert response.text == INDEX
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["content-security-policy"] == "frame-src 'self'"  # a page in a chat stays in its frame


async def test_built_files_are_served(built: AsyncClient) -> None:
    response = await built.get("/assets/app.js")
    assert response.text == "console.log(1)"
    assert "cache-control" not in response.headers


@pytest.mark.parametrize(
    ("path", "content_type"), [("/sw.js", "javascript"), ("/manifest.webmanifest", "application/manifest+json")]
)
async def test_the_service_worker_and_the_manifest_are_asked_for_again(
    built: AsyncClient, path: str, content_type: str
) -> None:
    response = await built.get(path)
    assert response.headers["cache-control"] == "no-cache"
    assert content_type in response.headers["content-type"]


async def test_the_api_is_unaffected(built: AsyncClient) -> None:
    assert (await built.get("/api/v1/projects")).status_code == HTTPStatus.OK
    assert (await built.get("/health")).status_code == HTTPStatus.OK
    for path in ("/api/v1/nope", "/api"):
        missing = await built.get(path)
        assert missing.status_code == HTTPStatus.NOT_FOUND
        assert missing.json() == {"detail": "Not Found"}
    assert (await built.post("/api/v1/nope")).status_code == HTTPStatus.NOT_FOUND


async def test_without_a_build_nothing_is_served(settings: Settings, tmp_path: Path) -> None:
    async for client in _client(settings, tmp_path / "dist"):
        assert (await client.get("/runs/run-1")).status_code == HTTPStatus.NOT_FOUND
