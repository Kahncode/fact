"""The Inbox's rows: one per task, filtered, searched, ordered, counted and paged by the API."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fact.core.models import Notification, Project, Run, Step
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

T0 = datetime(2026, 1, 1, tzinfo=UTC)
PROJECT = "/api/v1/projects/fact/inbox"
FILTERS = ("action", "instruction", "review", "error", "warning", "info")


def _task(number: int, priority: str = "medium", title: str = "") -> MirroredTask:
    return MirroredTask(
        key=f"gh:Acme/app#{number}", project="fact", title=title, state="open", labels=[], priority=priority
    )


def _item(minute: int, number: int | None = None, **fields: Any) -> Notification:  # noqa: ANN401 - any column
    """Return a failed run's item about issue `number`, sent `minute` minutes after `T0`."""
    given = {
        "notification_type": "run_failed",
        "severity": "error",
        "title": f"item {minute}",
        "body": "",
        "dedupe_key": f"item-{minute}",
        "task_key": number and f"gh:acme/app#{number}",
        "created_at": T0 + timedelta(minutes=minute),
        **fields,
    }
    return Notification(**given)


async def _add(app: FastAPI, *rows: Any, project: str | None = "fact") -> None:  # noqa: ANN401 - any model
    """Store the rows, the notifications in `project`, a run before what is about it."""
    async with app.state.sessions() as session, session.begin():
        project_id = project and await session.scalar(select(Project.id).where(Project.name == project))
        for row in sorted(rows, key=lambda row: not isinstance(row, Run)):
            if not isinstance(row, MirroredTask | Step):
                row.project_id = project_id
            session.add(row)
            await session.flush()


async def _page(client: AsyncClient, path: str = PROJECT, **params: Any) -> dict[str, Any]:  # noqa: ANN401 - a query
    response = await client.get(path, params=params)
    assert response.is_success, response.text
    return response.json()


async def _titles(client: AsyncClient, path: str = PROJECT, **params: Any) -> list[str]:  # noqa: ANN401 - a query
    return [row["item"]["title"] for row in (await _page(client, path, **params))["rows"]]


async def test_past_one_page_the_old_urgent_task_leads_and_every_count_is_exact(
    app: FastAPI, client: AsyncClient
) -> None:
    many = range(1, 121)
    every = len(many) + 1
    await _add(app, _task(500, "urgent", "Old and urgent"), *(_task(n, "low") for n in many))
    await _add(app, _item(0, 500, title="old"), *(_item(n, n, title=f"new {n}") for n in many))
    await _add(app, _item(200, 7, notification_type="prs_ready", severity="info", title="newest of 7"))

    pages = [await _page(client, "/api/v1/inbox", offset=offset) for offset in (0, 30, 60, 90, 120)]
    assert pages[0]["rows"][0]["task_title"] == "Old and urgent"
    keys = [row["key"] for page in pages for row in page["rows"]]
    assert (len(keys), len(set(keys))) == (every, every)
    for page in pages:
        assert page["total"] == every
        assert page["counts"] == {**dict.fromkeys(FILTERS, 0), "all": every, "error": 120, "review": 1}

    review = await _page(client, filter="review")
    assert (review["total"], review["counts"]) == (1, pages[0]["counts"])
    (row,) = review["rows"]
    assert (row["item"]["title"], len(row["item_ids"]), row["unread"]) == ("newest of 7", 2, True)
    assert await _titles(client, sort="newest", limit=2) == ["newest of 7", "new 120"]


async def test_the_resolved_rows_are_of_tasks_with_nothing_open_after_the_open_ones(
    app: FastAPI, client: AsyncClient
) -> None:
    done = {"resolved_at": T0 + timedelta(days=1), "read_at": T0}
    await _add(app, _task(1, "low"), _task(2, "urgent"), _task(3, "low"))
    await _add(app, _item(1, 1, title="open"), _item(5, 1, title="done, its task open", **done))
    await _add(app, _item(2, 2, title="done", **done), _item(4, 3, title="done later", **done))
    await _add(app, _item(3, title="of no task"), _item(6, title="of the factory", **done))
    await _add(app, _item(0, title="the factory's"), project=None)

    assert await _titles(client) == ["open", "of no task"]  # no priority: after every one
    listed = await _page(client, "/api/v1/inbox", resolved=True)
    assert [row["item"]["title"] for row in listed["rows"]] == [
        "the factory's",  # about no project
        "open",
        "of no task",
        "of the factory",
        "done later",  # by newest, whatever its priority
        "done",
    ]
    assert (listed["total"], listed["counts"]["all"]) == (6, 3)  # the counts are of what is open
    assert len(listed["rows"][1]["item_ids"]) == 1  # an open row holds what is open


async def _gate(app: FastAPI, minute: int, details: dict[str, Any]) -> None:
    """Add a run waiting at a gate with these details, and its item."""
    run_id, gate_id = f"run-{minute}", "needs_human-1"
    run = Run(id=run_id, workflow_id=run_id, workflow_type="standard", task_key=f"gh:acme/app#{minute}")
    outputs = {"gate_id": gate_id, "details": details}
    other = {"gate_id": "needs_human-2", "details": {"human_need": "action"}}  # another gate of the run
    steps = [
        Step(run_id=run_id, stage_id=stage, executor="gate", status="waiting", outputs=recorded)
        for stage, recorded in (("needs_human", outputs), ("other", other))
    ]
    key = f"{run_id}:gate:{gate_id}"
    item = _item(minute, run_id=run_id, notification_type="gate_waiting", severity="warning", dedupe_key=key)
    await _add(app, run, *steps, item)


@pytest.mark.parametrize(
    ("details", "expected"),
    [
        ({"human_need": "action", "action": "Add the key."}, "action"),
        ({"human_need": "instruction", "question": "Which?"}, "instruction"),
        ({"human_need": "retry"}, "instruction"),
        ({"summary": "Deploy?"}, "instruction"),  # a project's own choice
    ],
)
async def test_a_gate_is_under_what_it_asks(
    app: FastAPI, client: AsyncClient, details: dict[str, Any], expected: str
) -> None:
    await _gate(app, 1, details)
    counts = (await _page(client))["counts"]
    assert {name for name, count in counts.items() if count} == {"all", expected}


async def test_an_item_is_under_its_need_a_review_else_its_severity(app: FastAPI, client: AsyncClient) -> None:
    run = Run(id="held", workflow_id="held", workflow_type="standard", task_key="gh:acme/app#2")
    cases = {
        "action": [("task_held", "warning", None), ("deployment_approval", "warning", None)],
        "instruction": [("task_held", "warning", "held")],
        "review": [("prs_ready", "info", None)],
        "error": [("run_failed", "error", None), ("secret_scrubbed", "error", None)],
        "warning": [("secret_scrubbed", "warning", None)],
        "info": [("task_filed", "info", None), ("step_notice", "info", None)],
    }
    items = [(name, *case) for name, found in cases.items() for case in found]
    sent = [
        _item(n, n, title=name, notification_type=sort, severity=severity, run_id=run_id)
        for n, (name, sort, severity, run_id) in enumerate(items, 1)
    ]
    await _add(app, run, *sent)

    for name, found in cases.items():
        assert await _titles(client, filter=name) == [name] * len(found)


async def test_a_search_finds_a_row_by_what_it_names_never_by_its_body(app: FastAPI, client: AsyncClient) -> None:
    done = {"resolved_at": T0 + timedelta(days=1)}
    await _add(app, _task(42, title="Plan the Login page"), _task(7, title="Login with 100% of keys"), _task(8))
    await _add(app, _item(1, 42, title="first", body="kafka"), _item(2, 7, title="second", severity="warning"))
    await _add(app, _item(3, 8, title="Preview is up"), _item(4, 9, title="login, resolved", **done))

    async def found(q: str, **params: Any) -> set[str]:  # noqa: ANN401 - a query
        return set(await _titles(client, q=q, **params))

    assert await found("#42") == await found("42") == await found("GH:acme/app#42") == {"first"}
    assert await found("LOGIN plan") == {"first"}
    assert await found("preview") == {"Preview is up"}
    assert await found("kafka") == set()
    assert await found("100%") == {"second"}  # a wildcard is itself
    assert await found("login", filter="warning") == {"second"}
    assert await found("login", resolved=True) == {"first", "second", "login, resolved"}
    counts = (await _page(client, q="login", filter="warning"))["counts"]
    assert counts == {**dict.fromkeys(FILTERS, 0), "all": 2, "error": 1, "warning": 1}


async def test_the_row_of_an_item_is_found_on_whatever_page_only_where_the_list_has_it(
    app: FastAPI, client: AsyncClient
) -> None:
    done = {"resolved_at": T0 + timedelta(days=1)}
    await _add(app, _item(1, 1), _item(2, 1, notification_type="prs_ready", severity="info"), _item(3, 1, **done))
    listed = (await client.get("/api/v1/notifications", params={"resolved": "all"})).json()["items"]
    resolved, _newest, older = (item["id"] for item in listed)

    assert (await _page(client, item=older))["total"] == 1
    assert (await _page(client, item=older, filter="review"))["total"] == 1  # by its row's newest
    assert (await _page(client, item=older, filter="error"))["total"] == 0
    assert (await _page(client, item=resolved, resolved=True))["total"] == 0  # its task has something open


@pytest.mark.parametrize("path", [PROJECT, "/api/v1/inbox"])
async def test_only_what_asks_something_is_a_row_whatever_news_follows_it(
    app: FastAPI, client: AsyncClient, path: str
) -> None:
    asking = {"notification_type": "gate_waiting", "severity": "warning"}
    many = range(1, 206)
    news = ("run_failed", "task_filed", "step_notice", "secret_scrubbed", "budget_warning")
    await _add(app, _task(500, "urgent"), *(_task(n, "low") for n in many), _task(600, "urgent"))
    await _add(app, _item(0, 500, title="question", **asking), _item(900, 500, title="news of its task"))
    await _add(app, *(_item(n, n, title=f"asks {n}", **asking) for n in many))
    await _add(app, *(_item(910 + at, 600, notification_type=each) for at, each in enumerate(news)))
    await _add(app, _item(950, title="the factory's", notification_type="error"), project=None)

    page = await _page(client, path, asks=True, limit=5)

    # the factory's has no priority: across projects it comes last, as Home has no section for it
    assert [row["item"]["title"] for row in page["rows"]] == [
        "question",
        "asks 205",
        "asks 204",
        "asks 203",
        "asks 202",
    ]
    assert len(page["rows"][0]["item_ids"]) == 1
    every = 1 + len(many) + (path != PROJECT)
    assert (page["total"], page["counts"]["all"]) == (every, every)
    last = await _titles(client, path, asks=True, offset=every - 1)
    assert last == (["asks 1"] if path == PROJECT else ["the factory's"])
