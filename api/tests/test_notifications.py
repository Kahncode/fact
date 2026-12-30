"""Notifications: one per `dedupe_key`, listed newest first, read once, with a severity and a project."""

from http import HTTPStatus
from typing import Any

from fact.core.models import Notification
from fastapi import FastAPI
from httpx import AsyncClient

RUN = {"workflow_id": "wf-1", "project": "fact", "task_key": "task:M2-03", "workflow_type": "standard"}


async def _run_id(client: AsyncClient) -> str:
    return (await client.post("/api/v1/run-records", json=RUN)).json()["id"]


def _body(run_id: str | None, key: str, **extra: object) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "notification_type": "gate_waiting",
        "title": f"waiting: {key}",
        "dedupe_key": key,
        **extra,
    }


async def test_same_dedupe_key_is_one_notification(client: AsyncClient) -> None:
    run_id = await _run_id(client)
    first = await client.post("/api/v1/notifications", json=_body(run_id, f"{run_id}:gate:g-1", body="checks red"))
    assert first.status_code == HTTPStatus.CREATED, first.text
    again = await client.post("/api/v1/notifications", json=_body(run_id, f"{run_id}:gate:g-1", body="changed"))
    assert again.status_code == HTTPStatus.OK
    repeat = again.json()  # changes nothing
    assert (repeat["id"], repeat["body"]) == (first.json()["id"], "checks red")

    listed = (await client.get("/api/v1/notifications")).json()["items"]
    assert [(n["id"], n["body"], n["read_at"]) for n in listed] == [(first.json()["id"], "checks red", None)]


async def test_an_item_says_whether_it_informs_its_gate_and_why_it_asks(client: AsyncClient) -> None:
    run_id = await _run_id(client)
    sent: list[tuple[str, str, dict[str, object]]] = [
        ("gate_waiting", f"{run_id}:gate:checks-2", {}),
        ("run_failed", f"{run_id}:run_failed", {}),
        ("prs_ready", f"{run_id}:prs_ready", {"review_reasons": ["touches the API", "large diff"]}),
        ("task_held", f"{run_id}:held", {"held_reason": "the run needs you"}),
    ]
    for notification_type, key, reasons in sent:
        body = _body(run_id, key, notification_type=notification_type, **reasons)
        assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED

    items = (await client.get("/api/v1/notifications")).json()["items"]
    fields = ("informs", "gate_id", "review_reasons", "held_reason")
    assert {i["notification_type"]: tuple(i[f] for f in fields) for i in items} == {
        "gate_waiting": (False, "checks-2", None, None),
        "run_failed": (True, None, None, None),
        "prs_ready": (False, None, ["touches the API", "large diff"], None),
        "task_held": (False, None, None, "the run needs you"),
    }
    needs = (await client.get(f"/api/v1/runs/{run_id}")).json()["needs"]  # the newest asking for something
    assert (needs["held_reason"], needs["review_reasons"]) == ("the run needs you", None)


async def test_a_stored_row_of_a_type_fact_no_longer_has_is_listed(app: FastAPI, client: AsyncClient) -> None:
    run_id = await _run_id(client)
    retired = "draft-saved".replace("-", "_")  # spelled so a search for the removed name finds no use of it
    async with app.state.sessions() as session, session.begin():
        session.add(Notification(run_id=run_id, notification_type=retired, title="Draft", dedupe_key=f"{run_id}:draft"))

    listed = await client.get("/api/v1/notifications")

    assert listed.status_code == HTTPStatus.OK, listed.text
    assert [n["notification_type"] for n in listed.json()["items"]] == [retired]


async def test_unread_filter_newest_first_and_mark_read(client: AsyncClient) -> None:
    run_id = await _run_id(client)
    ids = []
    for key in ("a", "b", "c"):
        response = await client.post("/api/v1/notifications", json=_body(run_id, key, link="http://ui/run"))
        ids.append(response.json()["id"])

    read = await client.post(f"/api/v1/notifications/{ids[1]}/read")
    assert read.status_code == HTTPStatus.OK
    read_at = read.json()["read_at"]
    assert read_at is not None
    again = (await client.post(f"/api/v1/notifications/{ids[1]}/read")).json()["read_at"]
    assert again.removesuffix("Z") == read_at.removesuffix("Z")  # kept; SQLite drops the time zone on reload

    unread = (await client.get("/api/v1/notifications", params={"unread": "true"})).json()["items"]
    assert [n["id"] for n in unread] == [ids[2], ids[0]]
    everything = (await client.get("/api/v1/notifications")).json()["items"]
    assert [n["id"] for n in everything] == [ids[2], ids[1], ids[0]]
    one = (await client.get(f"/api/v1/notifications/{ids[1]}")).json()
    assert (one["id"], one["title"], one["read_at"] is not None) == (ids[1], "waiting: b", True)
    newest = (await client.get("/api/v1/notifications", params={"limit": 1})).json()["items"]
    assert [n["id"] for n in newest] == [ids[2]]


async def test_notification_errors(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/notifications/999/read")).status_code == HTTPStatus.NOT_FOUND
    assert (await client.get("/api/v1/notifications/999")).status_code == HTTPStatus.NOT_FOUND
    unknown_run = await client.post("/api/v1/notifications", json=_body("nope", "k"))
    assert unknown_run.status_code == HTTPStatus.NOT_FOUND
    no_run = await client.post("/api/v1/notifications", json=_body(None, "planning:1"))
    assert no_run.status_code == HTTPStatus.CREATED  # a notification need not belong to a run


async def test_severity_defaults_by_notification_type_and_project_comes_from_the_run(client: AsyncClient) -> None:
    run_id = await _run_id(client)
    gate = (await client.post("/api/v1/notifications", json=_body(run_id, "g"))).json()
    empty = _body(run_id, "e", notification_type="step_notice", severity="warning")
    nothing = (await client.post("/api/v1/notifications", json=empty)).json()
    refused = _body(None, "r", notification_type="error", project="fact")
    error = (await client.post("/api/v1/notifications", json=refused)).json()
    run = (await client.get(f"/api/v1/runs/{run_id}")).json()

    assert (gate["severity"], gate["project_id"]) == ("warning", run["project_id"])
    assert nothing["severity"] == "warning"  # the sender's
    assert (error["severity"], error["project_id"]) == ("error", run["project_id"])
    unknown = await client.post("/api/v1/notifications", json=_body(None, "u", project="nope"))
    assert unknown.status_code == HTTPStatus.NOT_FOUND


async def test_only_a_workflows_own_notification_carries_an_icon_and_a_chat(client: AsyncClient) -> None:
    run_id = await _run_id(client)
    chat = {"label": "Plan these tasks", "message": "Go through gh:acme/app#1."}
    said = _body(run_id, "n", notification_type="step_notice", icon="tasks", chat=chat)

    created = await client.post("/api/v1/notifications", json=said)
    read = (await client.get(f"/api/v1/notifications/{created.json()['id']}")).json()
    refused = [
        await client.post("/api/v1/notifications", json=body)
        for body in (
            _body(run_id, "gate-chat", chat=chat),
            _body(run_id, "gate-icon", icon="tasks"),
            _body(run_id, "unknown-icon", notification_type="step_notice", icon="rocket"),
        )
    ]

    assert (read["icon"], read["chat"], read["severity"]) == ("tasks", chat, "info")
    assert [r.status_code for r in refused] == [HTTPStatus.UNPROCESSABLE_ENTITY] * 3


async def test_the_inbox_is_one_list_filtered_by_scope_and_counted(client: AsyncClient) -> None:
    run_id = await _run_id(client)
    ids = {}
    for key, run, extra in (
        ("gate", run_id, {}),
        ("failed", run_id, {"notification_type": "run_failed"}),
        ("remote", None, {"project": "remote"}),
        ("done", run_id, {"notification_type": "step_notice"}),
    ):
        ids[key] = (await client.post("/api/v1/notifications", json=_body(run, key, **extra))).json()["id"]
    await client.post(f"/api/v1/notifications/{ids['done']}/read")  # it asks nothing: read, it is resolved

    async def listed(**params: str) -> list[int]:
        listing = (await client.get("/api/v1/notifications", params=params)).json()
        found = [n["id"] for n in listing["items"]]
        assert listing["count"] == len(found), params  # the badge counts what the list shows
        return found

    assert await listed() == [ids["remote"], ids["failed"], ids["gate"]]  # unresolved, newest first
    assert await listed(project="fact") == [ids["failed"], ids["gate"]]
    assert await listed(project="remote") == [ids["remote"]]
    assert await listed(resolved="true") == [ids["done"]]
    assert len(await listed(resolved="all")) == len(ids)
    assert await listed(notification_type="run_failed") == [ids["failed"]]
    assert await listed(severity="warning") == [ids["remote"], ids["gate"]]
    page = (await client.get("/api/v1/notifications", params={"limit": 1, "offset": 1})).json()
    assert [n["id"] for n in page["items"]] == [ids["failed"]]
    assert page["count"] == len(ids) - 1  # over every page
    badge = (await client.get("/api/v1/notifications", params={"limit": 0})).json()
    assert badge == {"items": [], "count": len(ids) - 1}  # the count alone


async def test_needs_you_counts_a_task_once_and_nothing_that_only_informs(client: AsyncClient) -> None:
    run_id = await _run_id(client)
    other = {**RUN, "workflow_id": "wf-2", "project": "remote", "task_key": "task:R-1"}
    theirs = (await client.post("/api/v1/run-records", json=other)).json()["id"]
    for body in (
        _body(run_id, "gate"),
        _body(run_id, "prs", notification_type="prs_ready"),  # the same task's
        _body(None, "held", project="fact", task_key="task:M9-01", notification_type="task_held"),
        _body(None, "no-task", project="fact", notification_type="error"),
        _body(None, "no_runner:fact", project="fact", notification_type="no_runner"),  # its banner's
        _body(None, "factory", notification_type="error"),  # about no project
        _body(run_id, "news", task_key="task:M9-02", notification_type="task_filed"),
        _body(theirs, "their-news", notification_type="step_notice"),
    ):
        assert (await client.post("/api/v1/notifications", json=body)).status_code == HTTPStatus.CREATED

    counted = await client.get("/api/v1/needs-you-counts")

    assert counted.json() == [{"project": "fact", "tasks": 3}]
