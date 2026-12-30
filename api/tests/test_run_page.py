"""What the run page gets: its links, its PRs, the handoff note and what the run needs from a person."""

from http import HTTPStatus

import pytest
from fact.core.enums import ProjectVisibility, RunOutcome, RunStatus, StepOutcome, StepStatus
from fact.core.models import Notification, Project, Run, Step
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
    assert detail["handoff_note"] is None  # not ended: no note yet
    assert detail["prs"] == []

    pr = {"repo": "Kahncode/fact", "number": 7, "url": "https://github.com/Kahncode/fact/pull/7"}
    output = {"output_type": "change_set", "state": "open", "url": pr["url"], "data": {"prs": [pr]}}
    await client.put(f"/api/v1/runs/{run['id']}/outputs/change_set", json=output)
    saved = await client.patch(f"/api/v1/runs/{run['id']}", json={"handoff_note": "# Handoff"})
    assert saved.status_code == HTTPStatus.OK

    detail = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["handoff_note"] == "# Handoff"
    assert detail["prs"] == [{**pr, "state": "open", "merge_review": None}]


async def test_a_list_of_runs_neither_returns_nor_selects_the_handoff_note(client: AsyncClient) -> None:
    run = await _make_run(client)
    await client.patch(f"/api/v1/runs/{run['id']}", json={"handoff_note": "# Handoff"})

    (listed,) = (await client.get("/api/v1/runs")).json()

    assert "handoff_note" not in listed
    assert "handoff_note" not in str(select(Run))


async def test_the_run_page_gets_what_the_run_needs_from_a_person(client: AsyncClient) -> None:
    run = await _make_run(client)
    assert (await client.get(f"/api/v1/runs/{run['id']}")).json()["needs"] is None
    for notification_type, key in (
        ("step_notice", "step_notice"),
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


async def test_a_notification_type_fact_no_longer_has_does_not_break_the_run_page(
    app: FastAPI, client: AsyncClient
) -> None:
    run = await _make_run(client)
    async with app.state.sessions() as session, session.begin():
        session.add(Notification(run_id=run["id"], notification_type="usage_wait", title="old", dedupe_key="old"))

    response = await client.get(f"/api/v1/runs/{run['id']}")

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()["needs"] is None
    listed = (await client.get("/api/v1/notifications")).json()["items"]
    assert [item["notification_type"] for item in listed] == ["usage_wait"]


async def test_a_run_is_read_with_each_stored_status_and_outcome(app: FastAPI, client: AsyncClient) -> None:
    run = await _make_run(client)
    ends = [(status, None) for status in RunStatus] + [(RunStatus.FINISHED, outcome) for outcome in RunOutcome]
    step_ends = [(status, None) for status in StepStatus] + [(StepStatus.FINISHED, outcome) for outcome in StepOutcome]
    async with app.state.sessions() as session, session.begin():
        for attempt, (status, outcome) in enumerate(step_ends, start=1):
            stored = {"status": status.value, "outcome": outcome and outcome.value}
            session.add(Step(run_id=run["id"], stage_id="implement", executor="agent", attempt=attempt, **stored))

    for status, outcome in ends:
        async with app.state.sessions() as session, session.begin():
            row = await session.get(Run, run["id"])
            row.status, row.outcome = status.value, outcome and outcome.value
        detail = await client.get(f"/api/v1/runs/{run['id']}")
        assert detail.status_code == HTTPStatus.OK, detail.text
        (listed,) = (await client.get("/api/v1/runs")).json()
        for shown in (detail.json(), listed):
            assert (shown["status"], shown["outcome"]) == (status, outcome)

    steps = {step["attempt"]: (step["status"], step["outcome"]) for step in detail.json()["steps"]}
    assert steps == dict(enumerate(step_ends, start=1))


async def test_a_step_outcome_fact_no_longer_has_does_not_break_the_run_page(app: FastAPI, client: AsyncClient) -> None:
    run = await _make_run(client)
    async with app.state.sessions() as session, session.begin():
        stored = {"status": "finished", "outcome": "rate_limited"}
        session.add(Step(run_id=run["id"], stage_id="implement", executor="agent", **stored))

    response = await client.get(f"/api/v1/runs/{run['id']}")

    assert response.status_code == HTTPStatus.OK, response.text
    assert [step["outcome"] for step in response.json()["steps"]] == ["failed_error"]


async def test_an_internal_task_has_no_tracker_link(client: AsyncClient) -> None:
    run = await _make_run(client, task_key="fact:fact/nightly")
    assert (await client.get(f"/api/v1/runs/{run['id']}")).json()["task_url"] is None


@pytest.mark.parametrize("viewer", ["factory admin", "member", "public viewer"])
async def test_every_viewer_gets_the_handoff_note_and_only_a_factory_admin_the_temporal_link(
    app: FastAPI, settings: Settings, client: AsyncClient, viewer: str
) -> None:
    """Temporal's UI is behind Cloudflare Access, which only factory admins pass (`docs/spec/ui.md`)."""
    _with_temporal_ui(app, settings)
    run = await _make_run(client)
    async with app.state.sessions() as session, session.begin():  # public, so a signed-out visitor reads it
        row = await session.scalar(select(Project).where(Project.name == "fact"))
        assert row is not None
        row.internal = False
        row.visibility = ProjectVisibility.PUBLIC
    cookie = {
        "factory admin": await admin_cookie(app),
        "member": await person(app, "ada", {"fact": "member"}),
        "public viewer": None,
    }[viewer]
    await client.patch(f"/api/v1/runs/{run['id']}", json={"handoff_note": "# Handoff"})

    async with _as(app, cookie) as reader:
        response = await reader.get(f"/api/v1/runs/{run['id']}")

    assert response.status_code == HTTPStatus.OK, response.text
    linked = response.json()["temporal_url"]
    assert bool(linked) is (viewer == "factory admin")
    assert response.json()["handoff_note"] == "# Handoff"  # whoever reads the run


async def test_no_temporal_link_without_a_temporal_ui(app: FastAPI, client: AsyncClient) -> None:
    run = await _make_run(client)
    async with _as(app, await admin_cookie(app)) as admin:
        detail = (await admin.get(f"/api/v1/runs/{run['id']}")).json()
    assert detail["temporal_url"] == ""
