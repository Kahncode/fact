"""Shared by the `POST /api/v1/runs` tests: the factory config, its settings and app, a fake Temporal, requests."""

from collections.abc import AsyncIterator, Iterator
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pytest
from fact.api import organizations
from fact.api.app import create_app
from fact.core.activity_contract import workflow_queue
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.models import Project
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import cookie_headers, person
from routing_env import FakeRoute, pin_of
from sqlalchemy import select
from task_repo import PROJECT, PROJECT_YAML, write
from temporalio.client import Client


def write_config(tmp_path: Path, checkout: Path) -> Path:
    """
    `acme`'s tasks are acme/app's issues; `remote` has no checkout nor a home; `broken`'s are acme/broken's.

    `acme` runs on its own pool `local` (cap 1), `broken` on its own `other`; `remote`'s pool is unknown, its config
    never read.
    """
    broken = tmp_path / "broken"
    own = "pools:\n  - name: other\nrunner_pool: other"
    write(
        broken,
        {".fact/project.yaml": PROJECT_YAML.replace("runner_pool: local", own).replace("acme/app", "acme/broken")},
    )
    yaml = checkout / ".fact" / "project.yaml"
    capped = "pools:\n  - name: local\n    max_concurrent_runs: 1\nrunner_pool: local"
    yaml.write_text(yaml.read_text(encoding="utf-8").replace("runner_pool: local", capped), encoding="utf-8")
    config = tmp_path / "fact.yaml"
    config.write_text(
        f"data_dir: {(tmp_path / 'data').as_posix()}\n"
        "ui:\n  url: http://fact.test/\n"
        f"projects:\n  - name: {PROJECT}\n    home: acme/home\n    path: {checkout.as_posix()}\n"
        "  - name: remote\n    home: acme/remote\n"
        f"  - name: broken\n    home: acme/home\n    path: {broken.as_posix()}\n",
        encoding="utf-8",
    )
    return config


class Connection:
    """`app.state.temporal` handing out one client for every namespace, recording which namespace each call asked for."""

    address = "test"

    def __init__(self, client: Client | None) -> None:
        self._client = client
        self.namespaces: list[str | None] = []

    async def client(self, namespace: str | None = None) -> Client:
        self.namespaces.append(namespace)
        if self._client is None:
            msg = "no Temporal in this test"
            raise RuntimeError(msg)
        return self._client


class FailingClient(FakeRoute):
    """Raise `errors` in turn from `start_workflow`, then accept; `route` routes each start (`FakeRoute`)."""

    def __init__(self, *errors: Exception) -> None:
        super().__init__()
        self.errors = list(errors)
        self.ids: list[str] = []
        self.types: list[str] = []
        self.inputs: list[RunInput] = []
        self.pins: list[str | None] = []  # the build id each start was pinned to

    async def start_workflow(
        self,
        wf_type: str,
        arg: RunInput,
        *,
        id: str,  # noqa: A002
        task_queue: str,
        **kwargs: Any,  # noqa: ANN401
    ) -> None:
        assert task_queue == workflow_queue(PROJECT)
        self.ids.append(id)
        self.types.append(wf_type)
        self.inputs.append(arg)
        self.pins.append(pin_of(kwargs))
        if self.errors:
            raise self.errors.pop(0)


async def start(client: AsyncClient, **body: Any) -> Any:  # noqa: ANN401
    return await client.post("/api/v1/runs", json={"project": PROJECT, **body})


async def with_role(app: FastAPI, name: str, role: str) -> AsyncClient:
    """
    Return a client signed in as a new person with `role` on `PROJECT`; close it after use.

    `PROJECT` moves to the `default` organization first: in a dev environment every project is internal, where no role
    counts.
    """
    async with app.state.sessions() as session, session.begin():
        row = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert row is not None
        row.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
    headers = cookie_headers(await person(app, name, {PROJECT: role}), "http://test")
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers)


async def finish(client: AsyncClient, run_id: str, outcome: str = "succeeded") -> None:
    update = {"status": "finished", "outcome": outcome, "started_at": "2026-11-01T00:00:00Z"}
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=update)).status_code == HTTPStatus.OK


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        application.state.temporal = Connection(None)
        yield application
