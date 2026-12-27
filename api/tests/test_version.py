"""`GET /version`: the API's version, and every version with open runs and the project versions they are pinned to."""

from http import HTTPStatus
from typing import Any

import pytest
from fact.api.factory_versions import record_current
from fact.core.agent_docs import docs_url
from fact.core.models import Run
from fact.core.settings_sections import PostHogSettings, PublicTemporalSettings, SentrySettings, TemporalSettings
from fact.core.version_models import FactoryVersion
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncSession

OLD, NEW = "a" * 40, "b" * 40
UNRECORDED = "c" * 12  # a version the API never ran, known only from its runs' build ids
HOME, CONFIG, NEXT_CONFIG = "d" * 40, "e" * 40, "f" * 40


async def _run(client: AsyncClient, workflow_id: str, build_id: str, status: str) -> None:
    body = {"workflow_id": workflow_id, "project": "fact", "task_key": "M1-03", "workflow_type": "standard"}
    run = (await client.post("/api/v1/run-records", json=body)).json()
    update = {"status": status, "worker_version": build_id, "home_sha": HOME, "config_version": build_id[13:]}
    response = await client.patch(f"/api/v1/runs/{run['id']}", json=update)
    assert response.status_code == HTTPStatus.OK


async def test_version_names_the_apis_and_every_version_with_open_runs_oldest_first(
    app: FastAPI, client: AsyncClient
) -> None:
    await record_current(app.state.sessions, OLD, "0.1.0")
    await record_current(app.state.sessions, NEW, "0.2.0")  # OLD stops being current now
    await record_current(app.state.sessions, NEW, "0.2.0")  # a restart of the same version changes nothing
    app.state.factory_version = (NEW, "0.2.0")
    await _run(client, "old-1", f"{OLD[:12]}+{CONFIG}", "waiting")
    await _run(client, "old-2", f"{OLD[:12]}+{NEXT_CONFIG}", "running")
    await _run(client, "old-3", f"{OLD[:12]}+{CONFIG}", "finished")  # ended: holds nothing
    await _run(client, "new-1", f"{NEW[:12]}+{CONFIG}", "running")
    await _run(client, "stray", f"{UNRECORDED}+{CONFIG}", "waiting")

    body = (await client.get("/api/v1/version")).json()

    assert (body["fact_version"], body["factory_sha"]) == ("0.2.0", NEW)
    assert body["local_factory"] is True  # the tests' environment is a dev one, as `fact dev`'s
    stray, old, new = body["open"]
    assert (stray["factory_sha"], stray["fact_version"], stray["superseded_at"]) == (UNRECORDED, None, None)
    assert (old["factory_sha"], old["fact_version"], old["open_runs"]) == (OLD, "0.1.0", 2)
    assert old["superseded_at"] is not None  # the drain limit counts from it
    assert [(p["build_id"], p["home_sha"], p["config_version"]) for p in old["pinned"]] == [
        (f"{OLD[:12]}+{CONFIG}", HOME, CONFIG),
        (f"{OLD[:12]}+{NEXT_CONFIG}", HOME, NEXT_CONFIG),
    ]
    assert (new["factory_sha"], new["superseded_at"]) == (NEW, None)
    # what a prompt for a person's coding agent names: the check at the API's commit, its own docs
    assert body["agents"] == {
        "docs_url": docs_url(app.state.settings),
        "check_command": f'uvx --python 3.15 --from "fact-sdk @ git+https://github.com/Kahncode/fact@{NEW}'
        '#subdirectory=sdk" fact-check .fact',
    }


async def test_version_reads_only_the_recorded_versions_open_runs_are_pinned_to(
    app: FastAPI, client: AsyncClient
) -> None:
    await record_current(app.state.sessions, OLD, "0.1.0")
    await record_current(app.state.sessions, NEW, "0.2.0")
    statements: list[str] = []
    read: list[str] = []

    def executed(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:  # noqa: ANN401
        statements.append(statement)

    def loaded(row: FactoryVersion, _context: object) -> None:
        read.append(row.factory_sha)

    engine = app.state.engine.sync_engine
    event.listen(engine, "before_cursor_execute", executed)
    event.listen(FactoryVersion, "load", loaded)
    try:
        assert (await client.get("/api/v1/version")).json()["open"] == []
        assert statements  # the open runs were read
        assert not [s for s in statements if "factory_versions" in s]

        await _run(client, "old-1", f"{OLD[:12]}+{CONFIG}", "waiting")
        (old,) = (await client.get("/api/v1/version")).json()["open"]
    finally:
        event.remove(engine, "before_cursor_execute", executed)
        event.remove(FactoryVersion, "load", loaded)
    assert old["factory_sha"] == OLD
    assert read == [OLD]


async def test_a_version_says_which_of_its_open_runs_are_of_facts_built_in_workflows(
    app: FastAPI, client: AsyncClient
) -> None:
    await _run(client, "edit-1", f"{OLD[:12]}+{CONFIG}", "waiting")
    async with app.state.sessions() as session, session.begin():
        await session.execute(update(Run).values(built_in=True))

    (old,) = (await client.get("/api/v1/version")).json()["open"]

    assert [(p["config_version"], p["built_in"]) for p in old["pinned"]] == [(CONFIG, True)]


async def test_two_instances_recording_the_same_new_version_at_once_both_start(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    await record_current(app.state.sessions, OLD, "0.1.0")
    await record_current(app.state.sessions, NEW, "0.2.0")  # the first instance
    original = AsyncSession.get

    async def not_yet(self: AsyncSession, entity: Any, ident: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        found = await original(self, entity, ident, **kwargs)
        return None if entity is FactoryVersion else found  # the second looked before the first one committed

    monkeypatch.setattr(AsyncSession, "get", not_yet)
    await record_current(app.state.sessions, NEW, "0.2.0")  # its insert breaks the key: no error
    monkeypatch.undo()

    async with app.state.sessions() as session:
        rows = {v.factory_sha: v.superseded_at for v in (await session.scalars(select(FactoryVersion))).all()}
    assert rows[OLD] is not None
    assert rows[NEW] is None  # still current: the second's supersede was rolled back with its insert


async def test_version_answers_the_telemetry_each_null_until_set(app: FastAPI, client: AsyncClient) -> None:
    unset = (await client.get("/api/v1/version")).json()["telemetry"]
    assert unset == {"sentry_dsn": None, "sentry_environment": None, "posthog_api_key": None, "posthog_host": None}

    settings = app.state.settings
    app.state.settings = settings.model_copy(
        update={
            "sentry": SentrySettings(dsn="https://k@o1.ingest.de.sentry.io/2", environment="production"),
            "posthog": PostHogSettings(api_key="phc_key", host="https://eu.i.posthog.com"),
        }
    )
    body = (await client.get("/api/v1/version")).json()["telemetry"]

    assert body == {
        "sentry_dsn": "https://k@o1.ingest.de.sentry.io/2",
        "sentry_environment": "production",
        "posthog_api_key": "phc_key",
        "posthog_host": "https://eu.i.posthog.com",
    }


async def test_version_answers_the_temporal_runners_connect_to_null_until_set(
    app: FastAPI, client: AsyncClient
) -> None:
    assert (await client.get("/api/v1/version")).json()["temporal"] is None

    public = PublicTemporalSettings(address="temporal.example:40123", server_name="temporal.example", ca_cert="PEM")
    settings = app.state.settings
    app.state.settings = settings.model_copy(
        update={"temporal": TemporalSettings(address="temporal.internal:7236", public=public)}
    )

    body = (await client.get("/api/v1/version")).json()["temporal"]
    assert body == {"address": "temporal.example:40123", "server_name": "temporal.example", "ca_cert": "PEM"}
