"""What the run page gets: its links, its PRs, the handoff note and what the run needs from a person."""

from http import HTTPStatus

import pytest
from fact.api import organizations
from fact.core.enums import ProjectVisibility
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.models import Project
from fact.core.settings import Settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from people import admin_cookie, cookie_headers, person
from run_records_env import _make_run
from sqlalchemy import select

TEMPORAL_UI = "http://temporal.test"


def _with_temporal_ui(app: FastAPI, settings: Settings) -> None:
    """Set `temporal.ui_url`, which the test settings leave unset as every environment's default does."""
    temporal = settings.temporal.model_copy(update={"ui_url": TEMPORAL_UI})
    app.state.settings = settings.model_copy(update={"temporal": temporal})


def _as(app: FastAPI, cookie: str | None) -> AsyncClient:
    headers = cookie_headers(cookie) if cookie else {}
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers)


async def test_the_run_page_gets_its_links_its_prs_and_the_handoff_note(
    app: FastAPI, settings: Settings, client: AsyncClient
) -> None:
    _with_temporal_ui(app, settings)
    run = await _make_run(client, workflow_id="run-gh-12-1", task_key="gh:o/r#12")
    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["task_url"] == "https://github.com/o/r/issues/12"
    assert detail["temporal_url"] == f"{TEMPORAL_UI}/namespaces/fact-fact/workflows/run-gh-12-1"
    assert detail["handoff_ref"] is None  # not ended: no note yet
    assert detail["prs"] == []

    pr = {"repo": "o/r", "number": 7, "url": "https://github.com/o/r/pull/7"}
    output = {"output_type": "change_set", "state": "open", "url": pr["url"], "data": {"prs": [pr]}}
    await client.put(f"/api/v1/runs/{run['id']}/outputs/change_set", json=output)
    note = f"runs/{run['id']}/handoff.md"
    assert (await client.put(f"/api/v1/artifacts/{note}", content=b"# Handoff")).status_code == HTTPStatus.NO_CONTENT

    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["handoff_ref"] == note
    assert detail["prs"] == [{**pr, "state": "open", "merge_review": None}]


async def test_the_run_page_gets_what_the_run_needs_from_a_person(client: AsyncClient) -> None:
    run = await _make_run(client)
    assert (await client.get(f"/api/v1/runs/{run['id']}")).json()["needs"] is None
    for notification_type, key in (
        ("run_finished", "run_finished"),
        ("gate_waiting", "gate:needs_human-1"),
    ):  # one only informs
        body = {
            "run_id": run["id"],
            "notification_type": notification_type,
            "title": notification_type,
            "dedupe_key": f"{run['id']}:{key}",
        }
        assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED

    needs = (await client.get(f"/api/v1/runs/{run['id']}")).json()["needs"]

    assert (needs["notification_type"], needs["gate_id"]) == (
        "gate_waiting",
        "needs_human-1",
    )  # answered in place, by its id


async def test_an_internal_task_has_no_tracker_link(client: AsyncClient) -> None:
    run = await _make_run(client, task_key="fact:fact/nightly")
    assert (await client.get(f"/api/v1/runs/{run['id']}")).json()["task_url"] is None


@pytest.mark.parametrize("viewer", ["factory admin", "member", "public viewer"])
async def test_only_a_factory_admin_gets_the_temporal_link(
    app: FastAPI, settings: Settings, client: AsyncClient, viewer: str
) -> None:
    """Temporal's UI is behind Cloudflare Access, which only factory admins pass (`11-ui-and-notifications.md`)."""
    _with_temporal_ui(app, settings)
    run = await _make_run(client)
    async with app.state.sessions() as session, session.begin():  # public, so a signed-out visitor reads it
        row = await session.scalar(select(Project).where(Project.name == "fact"))
        assert row is not None
        row.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
        row.visibility = ProjectVisibility.PUBLIC
    cookie = {
        "factory admin": await admin_cookie(app),
        "member": await person(app, "ada", {"fact": "member"}),
        "public viewer": None,
    }[viewer]

    async with _as(app, cookie) as reader:
        response = await reader.get(f"/api/v1/runs/{run['id']}")

    assert response.status_code == HTTPStatus.OK, response.text
    linked = response.json()["temporal_url"]
    assert bool(linked) is (viewer == "factory admin")


async def test_no_temporal_link_without_a_temporal_ui(app: FastAPI, client: AsyncClient) -> None:
    run = await _make_run(client)
    async with _as(app, await admin_cookie(app)) as admin:
        detail = (await admin.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["temporal_url"] == ""
