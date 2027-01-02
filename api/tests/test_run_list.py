"""`GET /api/v1/runs`: the Runs page's filters, active runs first then the newest, paging, and what a row shows."""

from datetime import timedelta
from http import HTTPStatus

import pytest
from fact.core.models import Notification, Run
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from run_list_env import T0, _ids


async def _run(client: AsyncClient, name: str, **body: str) -> str:
    fields = {"workflow_id": name, "project": "fact", "task_key": f"task:{name}", "workflow_type": "task", **body}
    response = await client.post("/api/v1/run-records", json=fields)
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()["id"]


async def _patch(client: AsyncClient, run_id: str, **body: str) -> None:
    assert (await client.patch(f"/api/v1/runs/{run_id}", json=body)).status_code == HTTPStatus.OK


async def _created(app: FastAPI, ages: dict[str, int]) -> None:
    """Set each run's `created_at` to `T0` plus its age in hours."""
    async with app.state.sessions() as session:
        for run_id, hours in ages.items():
            (await session.get(Run, run_id)).created_at = T0 + timedelta(hours=hours)
        await session.commit()


@pytest.fixture
async def runs(client: AsyncClient, app: FastAPI) -> None:
    """Make runs `a` (oldest) to `d`, one differing from the others in each filtered field."""
    ids = {
        "a": await _run(client, "a"),
        "b": await _run(client, "b", project="remote", started_by="scheduler", trigger="scheduler"),
        "c": await _run(client, "c", workflow_type="plan"),
        "d": await _run(client, "d"),
    }
    await _patch(client, ids["a"], status="finished", outcome="failed")
    await _patch(client, ids["c"], status="finished", outcome="succeeded")
    await _patch(client, ids["d"], status="finished", outcome="succeeded")
    await _created(app, {ids[name]: hours for hours, name in enumerate("abcd")})


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"project": "remote"}, ["b"]),
        ({"status": "queued"}, ["b"]),
        ({"open": "false"}, ["d", "c", "a"]),
        ({"outcome": "succeeded"}, ["d", "c"]),
        ({"started_by": "scheduler"}, ["b"]),
        ({"workflow_type": "plan"}, ["c"]),
        ({"task_key": "task:c"}, ["c"]),
        ({"workflow_id": "a"}, ["a"]),
        ({"since": (T0 + timedelta(hours=1)).isoformat(), "until": (T0 + timedelta(hours=3)).isoformat()}, ["b", "c"]),
        ({"since": "2026-01-01T03:00:00+02:00"}, ["b", "d", "c"]),  # 01:00 UTC
        ({"project": "fact", "outcome": "succeeded", "workflow_type": "task"}, ["d"]),
    ],
)
@pytest.mark.usefixtures("runs")
async def test_each_filter_narrows_the_list(client: AsyncClient, params: dict[str, str], expected: list[str]) -> None:
    assert await _ids(client, **params) == expected


@pytest.mark.usefixtures("runs")
async def test_a_project_s_runs_are_its_own_with_the_same_filters(client: AsyncClient) -> None:
    response = await client.get("/api/v1/projects/fact/runs", params={"outcome": "succeeded", "project": "remote"})
    assert [r["workflow_id"] for r in response.json()] == ["d", "c"]  # the path's project, a `project` query ignored
    assert [r["workflow_id"] for r in (await client.get("/api/v1/projects/remote/runs")).json()] == ["b"]


async def test_several_workflow_types_match_any_of_them(client: AsyncClient) -> None:
    for name, workflow_type in (("a", "task"), ("b", "plan"), ("c", "review")):
        await _run(client, name, workflow_type=workflow_type)

    assert sorted(await _ids(client, workflow_type=["task", "plan"])) == ["a", "b"]


@pytest.mark.usefixtures("runs")
async def test_active_runs_come_first_then_the_newest(client: AsyncClient) -> None:
    assert await _ids(client) == ["b", "d", "c", "a"]


async def test_paging_walks_every_run_once_in_order(client: AsyncClient, app: FastAPI) -> None:
    names = [f"r{i}" for i in range(7)]
    ids = {name: await _run(client, name) for name in names}
    for name in names:
        await _patch(client, ids[name], status="running" if name in {"r1", "r4"} else "finished")
    await _created(app, {ids[name]: hours for hours, name in enumerate(names)})
    pages = [await _ids(client, limit=3, offset=offset) for offset in (0, 3, 6, 9)]
    assert pages == [["r4", "r1", "r6"], ["r5", "r3", "r2"], ["r0"], []]


async def test_a_row_shows_its_task_title_current_stage_and_how_its_prs_merged(
    client: AsyncClient, app: FastAPI
) -> None:
    run_id = await _run(client, "a")
    manifest = [
        {"id": "implement", "label": "Implement", "executor": "agent"},
        {"id": "label_prs", "label": "Label", "executor": "github"},
    ]
    await _patch(client, run_id, status="running", manifest=manifest)
    async with app.state.sessions() as session:
        task = MirroredTask(key="task:a", project="fact", title="Do the thing")
        session.add(task)
        await session.flush()
        (await session.get(Run, run_id)).task_id = task.id
        await session.commit()
    steps = f"/api/v1/runs/{run_id}/steps"
    label = (
        await client.post(steps, json={"stage_id": "label_prs", "executor": "github", "started_at": T0.isoformat()})
    ).json()
    classification = {"classification": {"route": "human_review", "reasons": ["api change"]}}
    ended = (T0 + timedelta(seconds=5)).isoformat()
    body = {"status": "finished", "outcome": "passed", "ended_at": ended, "outputs": classification}
    await client.patch(f"/api/v1/steps/{label['id']}", json=body)
    later = (T0 + timedelta(minutes=1)).isoformat()
    await client.post(steps, json={"stage_id": "implement", "executor": "agent", "attempt": 2, "started_at": later})
    pr = {"repo": "Kahncode/fact", "number": 7, "url": "https://github.com/Kahncode/fact/pull/7", "head_sha": "abc"}
    output = {"output_type": "change_set", "state": "open", "url": pr["url"], "data": {"prs": [pr]}}
    await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=output)
    shown = {k: pr[k] for k in ("repo", "number", "url")}

    row = (await client.get("/api/v1/runs")).json()[0]

    assert row["task_title"] == "Do the thing"
    assert row["current_stage"] == {"id": "implement", "label": "Implement", "status": "running"}
    assert row["prs"] == [{**shown, "state": "open", "merge_review": None}]  # not merged: nothing to say yet

    merged = {**output, "state": "merged", "data": {"prs": [pr], "merge_review": "auto_merged"}}
    await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=merged)
    row = (await client.get("/api/v1/runs")).json()[0]
    # what happened, not what classify predicted (`human_review` above)
    assert row["prs"] == [{**shown, "state": "merged", "merge_review": "auto_merged"}]


async def test_the_runs_and_the_task_list_agree_on_which_tasks_wait_on_a_person(
    client: AsyncClient, app: FastAPI
) -> None:
    cases = ("own", "review", "earlier", "of-task", "news", "answered", "elsewhere", "problem")
    ids = {name: await _run(client, name, task_key=f"fact:fact/{name}") for name in cases}
    earlier = await _run(client, "earlier-1", task_key="FACT:fact/earlier")
    other = await _run(client, "elsewhere-1", project="remote", task_key="fact:fact/elsewhere")
    async with app.state.sessions() as session:
        project_id = (await session.get(Run, earlier)).project_id
        other_id = (await session.get(Run, other)).project_id

        def notify(name: str, notification_type: str = "gate_waiting", **fields: object) -> None:
            given = {"project_id": project_id, "title": name, "dedupe_key": name, **fields}
            session.add(Notification(notification_type=notification_type, **given))

        session.add_all(
            MirroredTask(key=f"fact:fact/{name}", project="fact", state="open", title=name) for name in cases
        )
        notify("own", run_id=ids["own"])
        notify("review", "prs_ready", run_id=ids["review"])
        notify("earlier", run_id=earlier)
        notify("of-task", "task_held", task_key="Fact:fact/of-task")
        notify("news", "run_failed", run_id=ids["news"])
        notify("answered", run_id=ids["answered"], resolved_at=T0)
        notify("elsewhere", project_id=other_id, run_id=other)
        notify("problem", "no_runner", run_id=ids["problem"])
        notify("about-no-task", "task_held")
        await session.commit()

    for path in ("/api/v1/runs", "/api/v1/projects/fact/runs"):
        rows = (await client.get(path)).json()
        waiting = {row["workflow_id"] for row in rows if row["needs_you"] and row["project_id"] == project_id}
        assert waiting == {"own", "review", "earlier", "earlier-1", "of-task"}

    for needs_you, names in ((True, waiting - {"earlier-1"}), (False, {"news", "answered", "elsewhere", "problem"})):
        params = {"queue_group": "running", "needs_you": needs_you}
        page = (await client.get("/api/v1/projects/fact/tasks", params=params)).json()
        assert ({task["title"] for task in page["tasks"]}, page["total"]) == (names, len(names))


async def test_a_malformed_change_set_or_classification_does_not_break_the_list(client: AsyncClient) -> None:
    run_id = await _run(client, "a")
    steps = f"/api/v1/runs/{run_id}/steps"
    label = (
        await client.post(steps, json={"stage_id": "label_prs", "executor": "github", "started_at": T0.isoformat()})
    ).json()
    body = {"status": "finished", "outcome": "passed", "outputs": {"classification": None}}
    assert (await client.patch(f"/api/v1/steps/{label['id']}", json=body)).status_code == HTTPStatus.OK
    output = {"output_type": "change_set", "state": "open", "data": {"prs": [{"repo": "Kahncode/fact"}]}}
    assert (await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=output)).status_code == HTTPStatus.OK

    response = await client.get("/api/v1/runs")

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()[0]["prs"] == []

    pr = {"repo": "Kahncode/fact", "number": 7, "url": "https://github.com/Kahncode/fact/pull/7"}
    output = {"output_type": "change_set", "state": "drafted", "data": {"prs": [pr]}}  # no change set's state
    assert (await client.put(f"/api/v1/runs/{run_id}/outputs/change_set", json=output)).status_code == HTTPStatus.OK
    row = (await client.get("/api/v1/runs")).json()[0]
    assert (row["prs"], row["outputs"][0]["state"]) == ([{**pr, "state": None, "merge_review": None}], "drafted")
