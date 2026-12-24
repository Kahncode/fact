"""The task lists and the preview read a page of rows, however many tasks the project has (Scale, `overview.md`)."""

from typing import Any

import pytest
from fact.api.candidates import PREVIEWED
from fact.api.mirror.derived import refresh
from fact.api.mirror.issue import TRUSTED
from fact.api.pool_pauses import set_pause
from fact.api.pools import all_pools
from fact.api.task_filter import PAGE_ROWS
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from test_mirror_reads import loaded_keys

PROJECT = "fact"
TASKS = f"/api/v1/projects/{PROJECT}/tasks"
QUEUE = f"/api/v1/projects/{PROJECT}/task-queue"
READY, PLANNED = 70, 40


def _key(number: int) -> str:
    return f"gh:fact/app#{number}"


def _issue(number: int, *labels: str, **fields: Any) -> MirroredTask:  # noqa: ANN401
    values = {"state": "open", "trust": TRUSTED, "work_type": "feature", "title": f"Task {number}"} | fields
    return MirroredTask(key=_key(number), project=PROJECT, labels=list(labels), **values)


@pytest.fixture
async def many(app: FastAPI) -> None:
    """Mirror #1 to #70 ready but #3 that waits on #2 and #4 held, then #101 to #140 planned under the epic #200."""
    ready = [_issue(n, "fact:ready") for n in range(1, READY + 1)]
    ready[2].blockers = [_key(2)]
    ready[3].labels = ["fact:ready", "fact:needs-human"]
    planned = [_issue(n, "fact:planned", "area:ui", parent=_key(200)) for n in range(101, 101 + PLANNED)]
    async with app.state.sessions() as session:
        session.add_all([*ready, *planned, _issue(200, "fact:planned", work_type=None)])
        await refresh(session)
        await session.commit()


@pytest.mark.usefixtures("many")
async def test_the_preview_reads_a_bounded_number_of_ready_tasks_and_counts_the_rest(client: AsyncClient) -> None:
    with loaded_keys() as keys:
        preview = (await client.get("/api/v1/scheduler/preview")).json()

    assert [t["task"]["task_id"] for t in preview["tasks"]] == [str(n) for n in range(1, PREVIEWED + 1)]
    assert len(keys) == PREVIEWED
    more = {load["project"]: load["more_ready"] for load in preview["projects"]}
    assert more == {PROJECT: READY - PREVIEWED, "remote": 0}
    activity = {row["project"]: row for row in (await client.get("/api/v1/project-activity")).json()}
    assert activity[PROJECT]["next_up"] == READY - 2  # but the two held


@pytest.mark.parametrize(("paused", "next_up"), [(False, READY - PREVIEWED), (True, 0)])
async def test_no_task_is_next_up_while_every_pool_is_paused_though_each_previewed_one_is_held_by_itself(
    app: FastAPI, client: AsyncClient, *, paused: bool, next_up: int
) -> None:
    held = [_issue(n, "fact:ready", "fact:needs-human") for n in range(1, PREVIEWED + 1)]
    free = [_issue(n, "fact:ready") for n in range(PREVIEWED + 1, READY + 1)]
    async with app.state.sessions() as session:
        session.add_all([*held, *free])
        await refresh(session)
        await session.commit()
        for pool in await all_pools(app.state.settings, session) if paused else []:
            await set_pause(session, pool.name, None, "holiday", "person ada", only_later=False)

    activity = {row["project"]: row for row in (await client.get("/api/v1/project-activity")).json()}

    assert activity[PROJECT]["next_up"] == next_up


@pytest.mark.usefixtures("many")
@pytest.mark.parametrize(
    ("params", "total"),
    [
        ({"state": "planned"}, PLANNED + 1),
        ({"label": "AREA:UI", "type": "feature", "text": "task 1"}, PLANNED),
        ({"shown_state": "planned", "sort": "title"}, PLANNED + 1),
        ({"sort": "newest", "priority": "medium", "scope": "all"}, READY + PLANNED + 1),
        ({"sort": "cost", "complexity": "standard", "offset": "60"}, READY + PLANNED + 1),
    ],
)
async def test_any_filter_reads_one_page_of_rows_and_counts_every_match(
    client: AsyncClient, params: dict[str, str], total: int
) -> None:
    with loaded_keys() as keys:
        page = (await client.get(TASKS, params=params)).json()

    assert (len(page["tasks"]), page["total"], page["closed"]) == (PAGE_ROWS, total, 0)
    placed = any(task["queue"] in {"next", "held"} for task in page["tasks"])  # a ready task's place is the preview's
    assert len(keys) <= PAGE_ROWS + (PREVIEWED if placed else 0)


@pytest.mark.usefixtures("many")
async def test_the_queue_numbers_the_first_ready_tasks_and_lists_the_rest_without_a_position(
    client: AsyncClient,
) -> None:
    summary = (await client.get(QUEUE)).json()
    pages = [
        (await client.get(TASKS, params={"queue_group": "next", "offset": offset})).json()
        for offset in range(0, READY, PAGE_ROWS)
    ]

    counts = {group["group"]: group["count"] for group in summary["groups"]}
    assert counts == {"next": READY - 2, "needs_you": 1}  # #3 joins Next up: it is no longer among the held
    assert (summary["optimistic"], summary["open_tasks"]) == (1, READY + PLANNED + 1)
    assert {page["total"] for page in pages} == {READY - 1}
    tasks = [task for page in pages for task in page["tasks"]]
    numbered = [n for n in range(1, PREVIEWED + 1) if n not in {3, 4}]
    assert [(t["id"], t["position"]) for t in tasks[: len(numbered)]] == [
        (str(n), place) for place, n in enumerate(numbered, start=1)
    ]
    joined, *rest = tasks[len(numbered) :]
    assert (joined["id"], joined["optimistic_position"], joined["after"]) == ("3", len(numbered) + 1, [_key(2)])
    assert joined["related"] == [{"key": _key(2), "shown_state": "ready"}]
    assert [(t["id"], t["queue"], t["position"]) for t in rest] == [
        (str(n), "next", None) for n in range(PREVIEWED + 1, READY + 1)
    ]
