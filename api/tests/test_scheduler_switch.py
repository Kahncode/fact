"""
The scheduler switch: in dev `fact scheduler on|off`, kept in the database so an API restart keeps it; none elsewhere.

`start_next` itself checks it (`test_start_next`); here only where it lives and who has it.
"""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path

import pytest
from fact.api.app import create_app
from fact.api.auth import AuthClass
from fact.core.local_auth import auth_headers
from fact.core.settings import CONFIG_VAR, AppEnv, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from scheduler_env import FakeTemporal


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """No project: `start_next` reads nothing and starts nothing."""
    config = tmp_path / "fact.yaml"
    config.write_text(f"data_dir: {(tmp_path / 'data').as_posix()}\nprojects: []\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_VAR, str(config))
    reset_settings()
    yield Settings()
    reset_settings()


async def test_off_survives_an_api_restart(settings: Settings) -> None:
    first = create_app(settings)
    async with first.router.lifespan_context(first):
        transport = ASGITransport(app=first, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test", headers=auth_headers(settings)) as client:
            assert (await client.get("/api/v1/scheduler")).json() == {"switch": True, "on": True}  # on when never set
            assert (await client.post("/api/v1/scheduler/off")).json()["on"] is False

    restarted = create_app(settings)
    async with restarted.router.lifespan_context(restarted):
        transport = ASGITransport(app=restarted, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test", headers=auth_headers(settings)) as client:
            assert (await client.get("/api/v1/scheduler")).json()["on"] is False


@pytest.fixture
async def prod_app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings.model_copy(update={"env": AppEnv.PRODUCTION}))
    async with application.router.lifespan_context(application):
        application.state.temporal = FakeTemporal(forbid=True)
        yield application


async def test_prod_has_no_switch_but_run_next(prod_app: FastAPI) -> None:
    prod_app.state.auth.add_token("service-token", AuthClass.SERVICE)  # a hosted factory's service token
    transport = ASGITransport(app=prod_app, raise_app_exceptions=False)
    headers = {"Authorization": "Bearer service-token"}
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
        assert (await client.post("/api/v1/scheduler/on")).status_code == HTTPStatus.NOT_FOUND
        assert (await client.post("/api/v1/scheduler/off")).status_code == HTTPStatus.NOT_FOUND
        assert (await client.get("/api/v1/scheduler")).json() == {"switch": False, "on": None}
        run_next = await client.post("/api/v1/scheduler/run-next")
        assert run_next.status_code == HTTPStatus.OK, run_next.text
