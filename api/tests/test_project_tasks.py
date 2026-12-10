"""
The Tasks page's API against the fake GitHub: the list from the mirror with the queue, a task's detail, Mark ready, Release.
"""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fact.api import organizations
from fact.api.mirror import store as mirror_store
from fact.api.mirror.compute import load
from fact.api.routers.project_tasks import VIEW_HYDRATE_AFTER
from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.factory_project import DEFAULT_ORGANIZATION
from fact.core.github import app as github_app
from fact.core.models import Notification, Project, Run, Step
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from issues_env import PROJECT, write_issues_config
from mirror_github import FakeApp, MirrorGitHub
from people import cookie_headers, person
from scheduler_env import connect_runner
from sqlalchemy import select

READY, PLANNED, NEEDS_HUMAN = "fact:ready", "fact:planned", "fact:needs-human"
TASKS = f"/api/v1/projects/{PROJECT}/tasks"
T0 = datetime(2026, 1, 1, tzinfo=UTC)
BODY = "Depends on #2\n\n## Acceptance criteria\n\n- [ ] it works\n"


@pytest.fixture
def github() -> MirrorGitHub:
    github = MirrorGitHub()
    github.add(1, READY, "type:bug", body=BODY)  # its dependency is done: ready
    github.add(2, READY, state="closed", reason="completed")  # closed: not listed
    github.add(3, READY, blocked_by=[4])
    github.add(4, PLANNED)
    github.add(5, READY, NEEDS_HUMAN)
    github.add(6, READY)  # has a run in progress
    github.add(7)  # no `fact:*` label: not a task
    github.add(10, PLANNED)  # a planned parent gates its sub-issue
    github.add(11, READY, parent=10)
    github.add(12, "fact:idea", READY)  # an idea, whatever else it carries
    return github


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: MirrorGitHub) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_issues_config(tmp_path)))
    monkeypatch.setattr(github_app, "shared_app", lambda _settings=None: FakeApp(github))
    reset_settings()
    yield Settings()
    reset_settings()


async def _mirror(app: FastAPI, github: MirrorGitHub) -> None:
    """Mirror the fake GitHub's issues, as the task sync does: the list reads only the mirror."""
    await sync_pass(app.state.settings, app.state.sessions, FakeApp(github), Deadline(60))  # type: ignore[arg-type]


async def _add_run(client: AsyncClient, n: int, task: str, trigger: str = "manual", **update: str) -> str:
    body = {"workflow_id": f"run-{n}", "project": PROJECT, "task_key": task, "workflow_type": "standard"}
    body["trigger"] = trigger
    run = (await client.post("/api/v1/run-records", json=body)).json()
    if update:
        await client.patch(f"/api/v1/runs/{run['id']}", json=update)
    return run["id"]


async def test_each_open_task_gets_its_state_and_place_in_the_queue(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)
    await connect_runner(app.state, f"{PROJECT}/local")
    await _add_run(client, 1, "gh:acme/app#6", trigger="plan")  # a planning run: the UI shows the task Planning
    failed = await _add_run(client, 2, "gh:acme/app#1", status="finished", outcome="failed")  # ended: not running
    pr = {"repo": "acme/app", "number": 9, "url": "https://github.test/acme/app/pull/9"}
    change_set = {"output_type": "change_set", "state": "closed", "data": {"prs": [pr]}}
    await client.put(f"/api/v1/runs/{failed}/outputs/change_set", json=change_set)

    tasks = (await client.get(TASKS)).json()

    states = {t["key"].removeprefix("gh:acme/app"): (t["state"], t["blocked_by"]) for t in tasks}
    assert states == {
        "#1": ("ready", []),
        "#3": ("blocked", ["gh:acme/app#4"]),
        "#4": ("planned", []),
        "#5": ("needs_human", []),
        "#6": ("running", []),
        "#10": ("planned", ["gh:acme/app#11"]),  # its open sub-issue
        "#11": ("blocked", ["gh:acme/app#10"]),  # its parent is not marked ready
        "#12": ("idea", []),
    }
    split = {t["id"]: (t["waiting_on"], t["gated_by"]) for t in tasks if t["blocked_by"]}
    assert split == {"3": (["gh:acme/app#4"], None), "10": (["gh:acme/app#11"], None), "11": ([], "gh:acme/app#10")}
    parent = next(t for t in tasks if t["key"] == "gh:acme/app#10")
    assert (parent["sub_issues"], parent["labels"]) == (["gh:acme/app#11"], [PLANNED])
    assert next(t for t in tasks if t["key"] == "gh:acme/app#11")["parent"] == "gh:acme/app#10"
    last = {t["id"]: t["last_run"] and (t["last_run"]["id"], t["last_run"]["outcome"]) for t in tasks}
    assert (last["1"], last["3"]) == ((failed, "failed"), None)
    triggers = {t["id"]: t["last_run"]["trigger"] for t in tasks if t["last_run"]}
    assert triggers == {"1": "manual", "6": "plan"}
    prs = next(t for t in tasks if t["id"] == "1")["last_run"]["prs"]
    assert [(p["number"], p["state"]) for p in prs] == [(9, "closed")]  # its change set's
    places = [(t["id"], t["queue"], t["position"], t["hold"]) for t in tasks]
    assert places == [  # the order the page lists them: running, the queue in start order, held, not ready
        ("6", "running", None, None),
        ("1", "next", 1, None),
        ("11", "held", None, "parent"),
        ("3", "held", None, "dependency"),
        ("5", "held", None, "needs_human"),
        ("10", "not_ready", None, None),
        ("12", "not_ready", None, None),
        ("4", "not_ready", None, None),
    ]


async def test_filters_narrow_the_list(app: FastAPI, client: AsyncClient, github: MirrorGitHub) -> None:
    await _mirror(app, github)

    async def keys(**params: str) -> list[str]:
        return sorted(t["id"] for t in (await client.get(TASKS, params=params)).json())

    assert await keys(state="blocked") == ["11", "3"]
    assert await keys(type="bug") == ["1"]
    assert await keys(priority="medium", complexity="standard", state="planned") == ["10", "4"]
    assert await keys(text="ISSUE 5") == ["5"]
    assert await keys(scope="closed") == ["2"]
    assert len(await keys(scope="all")) == 9  # noqa: PLR2004 - the 8 open ones and the closed one
    closed = (await client.get(TASKS, params={"scope": "closed"})).json()[0]
    assert (closed["state"], closed["queue"], closed["position"]) == ("closed", None, None)
    assert (await client.get(TASKS, params={"state": "nope"})).status_code == 422  # noqa: PLR2004
    assert (await client.get("/api/v1/projects/nope/tasks")).status_code == 404  # noqa: PLR2004


async def test_closed_since_lists_the_tasks_closed_in_the_window(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    github.issues[2].closed = 60  # closed 2026-11-01T01:00Z, as completed
    github.add(8, READY, state="closed", reason="not_planned", closed=600)
    await _mirror(app, github)

    async def closed(since: str) -> list[tuple[str, str, str]]:
        found = (await client.get(TASKS, params={"scope": "closed", "closed_since": since})).json()
        return sorted((t["id"], t["close_reason"], t["closed_at"]) for t in found)

    assert await closed("2026-11-01T05:00:00Z") == [("8", "not_planned", "2026-11-01T10:00:00Z")]
    assert [t[0] for t in await closed("2026-11-01T01:00:00")] == ["2", "8"]  # naive reads as UTC
    assert await closed("2026-11-02T00:00:00Z") == []


async def test_closed_tasks_come_newest_closed_first_in_pages(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    github.issues[2].closed = 60
    github.add(8, READY, "area:ui", state="closed", reason="completed", closed=600)
    github.add(9, READY, state="closed", reason="completed", closed=300)
    await _mirror(app, github)

    async def ids(**params: str | int) -> list[str]:
        return [t["id"] for t in (await client.get(TASKS, params={"scope": "closed", **params})).json()]

    assert await ids() == ["8", "9", "2"]
    assert await ids(limit=2) == ["8", "9"]
    assert await ids(limit=2, offset=2) == ["2"]
    assert await ids(label="AREA:UI") == ["8"]


async def test_task_detail_has_its_runs_and_tracker_url(app: FastAPI, client: AsyncClient) -> None:
    first = await _add_run(client, 1, "gh:acme/app#1", status="finished", outcome="failed")
    second = await _add_run(client, 2, "gh:acme/app#1")
    await _add_run(client, 3, "gh:acme/app#3")  # another task's
    async with app.state.sessions() as session:  # fixed times: the wall clock can step back between two requests
        for run_id, minute in ((first, 0), (second, 1)):
            (await session.get_one(Run, run_id)).created_at = T0 + timedelta(minutes=minute)
        await session.commit()

    async with app.state.sessions() as session:  # the gate the newest run waits at: what the task needs
        question = {"title": "Approve the plan?", "body": "Is it right?", "dedupe_key": f"{second}:gate:g-1"}
        session.add(Notification(run_id=second, notification_type="gate_waiting", **question))
        await session.commit()

    detail = (await client.get(f"{TASKS}/gh:acme/app%231")).json()

    assert [r["id"] for r in detail["runs"]] == [second, first]  # newest first
    assert detail["url"] == "https://github.test/acme/app/issues/1"
    assert (detail["state"], detail["body"], detail["acceptance_criteria"]) == ("running", BODY, ["it works"])
    assert detail["depends_on"] == ["gh:acme/app#2"]
    assert detail["queue"] == "running"  # read into the mirror on open: the list knows it now
    assert (detail["needs"]["run_id"], detail["needs"]["title"]) == (second, "Approve the plan?")
    assert (await client.get(f"{TASKS}/gh:acme/app%2399")).status_code == 404  # noqa: PLR2004


async def test_a_task_created_by_a_planning_commit_names_its_session(client: AsyncClient) -> None:
    planner = await _add_run(client, 1, "fact:issues/plan-1", trigger="plan", status="finished", outcome="succeeded")
    other = await _add_run(client, 2, "gh:acme/app#6")  # not a planning run: its `tasks` output names no session
    for run_id, created in ((planner, {"t1": "gh:acme/app#1"}), (other, {"f1": "gh:acme/app#3"})):
        tasks = {"output_type": "tasks", "data": {"created": created, "edited": ["gh:acme/app#4"]}}
        await client.put(f"/api/v1/runs/{run_id}/outputs/tasks", json=tasks)

    planned = (await client.get(f"{TASKS}/gh:acme/app%231")).json()
    edited = (await client.get(f"{TASKS}/gh:acme/app%234")).json()
    filed = (await client.get(f"{TASKS}/gh:acme/app%233")).json()

    assert planned["planned_by"] == {"run": planner, "task_key": "fact:issues/plan-1"}
    assert (edited["planned_by"], filed["planned_by"]) == (None, None)  # edited, or created by a run that is no session


async def test_a_mirrored_tasks_page_shows_its_body_from_the_mirror_then_hydrates_it_once_stale(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)
    github.issues[1].body = "Edited on GitHub."
    github.requests.clear()

    detail = (await client.get(f"{TASKS}/gh:acme/app%231")).json()

    assert (detail["body"], detail["acceptance_criteria"], detail["state"]) == (BODY, ["it works"], "ready")
    assert github.requests == []  # synced just now: neither the task source nor a hydrate read GitHub

    async with app.state.sessions() as session:
        row = await mirror_store.find(session, "gh:acme/app#1")
        assert row is not None
        row.synced_at = datetime.now(UTC) - VIEW_HYDRATE_AFTER - timedelta(seconds=1)
        await session.commit()

    detail = (await client.get(f"{TASKS}/gh:acme/app%231")).json()

    assert detail["body"] == BODY  # answered from the mirror
    assert github.paths("GET", "/repos/acme/app/issues/1") == []  # the task source never read it
    async with app.state.sessions() as session:  # the hydrate after the response brought the edit in
        assert (await load(session))["gh:acme/app#1"].body == "Edited on GitHub."


async def _stale(app: FastAPI, key: str) -> None:
    async with app.state.sessions() as session:
        row = await mirror_store.find(session, key)
        assert row is not None
        row.synced_at = datetime.now(UTC) - VIEW_HYDRATE_AFTER - timedelta(seconds=1)
        await session.commit()


@asynccontextmanager
async def _reader(app: FastAPI, role: str | None) -> AsyncIterator[AsyncClient]:
    """Make the project public; yield a client of a person with `role` on it, or of an anonymous visitor for None."""
    async with app.state.sessions() as session, session.begin():
        row = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert row is not None
        row.organization = (await organizations.ensure(session))[DEFAULT_ORGANIZATION]
        row.visibility = "public"
    headers = cookie_headers(await person(app, f"reader-{role}", {PROJECT: role})) if role else {}
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as reader:
        yield reader


@pytest.mark.parametrize("role", [None, "viewer"])
async def test_a_reader_without_a_member_s_role_reads_the_mirror_only(
    app: FastAPI, github: MirrorGitHub, role: str | None
) -> None:
    await _mirror(app, github)
    await _stale(app, "gh:acme/app#1")
    github.add(20, READY)  # on GitHub, not mirrored yet
    github.issues[1].body = "Edited on GitHub."
    github.requests.clear()

    async with _reader(app, role) as reader:
        mirrored = await reader.get(f"{TASKS}/gh:acme/app%231")
        unmirrored = await reader.get(f"{TASKS}/gh:acme/app%2320")

    assert (mirrored.status_code, mirrored.json()["body"]) == (200, BODY)
    assert unmirrored.status_code == 404  # noqa: PLR2004
    assert github.requests == []  # neither read the tracker nor hydrated the stale row
    async with app.state.sessions() as session:
        assert (await load(session))["gh:acme/app#1"].body == BODY


async def test_a_member_s_read_of_a_stale_task_page_hydrates_it(app: FastAPI, github: MirrorGitHub) -> None:
    await _mirror(app, github)
    await _stale(app, "gh:acme/app#1")
    github.issues[1].body = "Edited on GitHub."

    async with _reader(app, "member") as reader:
        detail = (await reader.get(f"{TASKS}/gh:acme/app%231")).json()

    assert detail["body"] == BODY  # answered from the mirror
    async with app.state.sessions() as session:  # the hydrate after the response brought the edit in
        assert (await load(session))["gh:acme/app#1"].body == "Edited on GitHub."


async def test_task_totals_sum_known_costs_and_count_unknown_ones(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)
    runs = [await _add_run(client, n, "gh:acme/app#1", status="finished", outcome="failed") for n in (1, 2)]
    async with app.state.sessions() as session:
        for run_id, (machine, cost, unknown) in zip(runs, ((60.0, "1.25", 0), (30.5, "0.50", 2)), strict=True):
            run = await session.get_one(Run, run_id)
            run.machine_seconds, run.human_wait_seconds, run.cost_usd, run.cost_unknown_steps = (
                machine,
                5,
                cost,
                unknown,
            )
        await session.commit()

    totals = {t["id"]: t["totals"] for t in (await client.get(TASKS)).json()}
    detail = (await client.get(f"{TASKS}/gh:acme/app%231")).json()

    expected = {
        "runs": 2,
        "machine_seconds": 90.5,
        "human_wait_seconds": 10.0,
        "cost_usd": "1.750000",
        "cost_unknown_steps": 2,
    }
    assert totals["1"] == detail["totals"] == expected
    never_ran = {"runs": 0, "machine_seconds": 0, "human_wait_seconds": 0, "cost_usd": "0", "cost_unknown_steps": 0}
    assert totals["3"] == never_ran


async def test_mark_ready_adds_the_label_and_mirrors_it(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    response = await client.post(f"{TASKS}/gh:acme/app%234/ready")

    assert response.status_code == 200  # noqa: PLR2004
    assert READY in github.issues[4].labels
    assert PLANNED not in github.issues[4].labels  # a planned task becomes a ready one
    assert response.json()["state"] == "ready"
    assert response.json()["labels"] == [READY]
    async with app.state.sessions() as session:
        assert READY in (await load(session))["gh:acme/app#4"].labels
    assert (await client.post(f"{TASKS}/gh:acme/app%232/ready")).status_code == 409  # noqa: PLR2004 - closed


async def test_mark_ready_refuses_an_idea(client: AsyncClient, github: MirrorGitHub) -> None:
    labels = list(github.issues[12].labels)

    response = await client.post(f"{TASKS}/gh:acme/app%2312/ready")

    assert response.status_code == 409  # noqa: PLR2004
    assert github.issues[12].labels == labels


async def test_release_removes_the_hold_and_resolves_its_notification(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)  # #5 is first seen held: it gets its run-less `task_held`
    held = {"notification_type": "task_held", "resolved": "false"}
    assert [n["task_key"] for n in (await client.get("/api/v1/notifications", params=held)).json()["items"]] == [
        "gh:acme/app#5"
    ]

    response = await client.post(f"{TASKS}/gh:acme/app%235/release")

    assert response.status_code == 200  # noqa: PLR2004
    assert NEEDS_HUMAN not in github.issues[5].labels
    assert response.json()["state"] == "ready"
    assert (await client.get("/api/v1/notifications", params=held)).json()["items"] == []
    assert (await client.post(f"{TASKS}/gh:acme/app%232/release")).status_code == 409  # noqa: PLR2004 - closed


async def test_tracker_links_search_the_tracker_with_the_pages_filters(client: AsyncClient) -> None:
    links = (await client.get(f"/api/v1/projects/{PROJECT}/tracker", params={"text": "login", "type": "bug"})).json()

    assert links["tasks_url"] == "https://github.com/acme/app/issues"
    assert links["search_url"] == (
        "https://github.com/acme/app/issues?q=is%3Aissue+is%3Aopen+label%3A%22type%3Abug%22+login"
    )
    assert (await client.get("/api/v1/projects/nope/tracker")).status_code == 404  # noqa: PLR2004


async def test_a_paused_project_still_shows_each_tasks_own_hold(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)
    await client.post(f"/api/v1/projects/{PROJECT}/pause")

    tasks = {t["id"]: t for t in (await client.get(TASKS)).json() if t["queue"] == "held"}

    assert {i: (t["hold"], t["task_hold"]) for i, t in tasks.items()} == {
        "1": ("paused", None),
        "3": ("paused", "dependency"),
        "5": ("paused", "needs_human"),
        "6": ("paused", None),
        "11": ("paused", "parent"),
    }
    assert tasks["3"]["task_hold_detail"] == "waits on gh:acme/app#4"


async def test_each_latest_run_says_what_it_waits_for(app: FastAPI, client: AsyncClient, github: MirrorGitHub) -> None:
    await _mirror(app, github)
    steps = {  # the task's latest run's status, and its steps oldest first: (stage, executor, status, outcome, outputs)
        1: ("running", [("implement", "agent", "running", None, None)]),
        3: (
            "waiting",
            [("implement", "agent", "finished", "passed", None), ("wait_for_review", "github", "waiting", None, None)],
        ),
        5: ("waiting", [("needs_human", "gate", "waiting", None, None)]),
        6: ("waiting", [("implement", "agent", "finished", "failed_error", None)]),  # between steps: no wait
    }
    ids = {n: await _add_run(client, n, f"gh:acme/app#{n}", status=status) for n, (status, _) in steps.items()}
    async with app.state.sessions() as session:
        for n, (_, rows) in steps.items():
            run = await session.get_one(Run, ids[n])
            run.manifest = [{"id": "implement", "label": "Implementing", "executor": "agent"}]
            for minute, (stage, executor, status, outcome, outputs) in enumerate(rows):
                at = T0 + timedelta(minutes=minute)
                step = {
                    "stage_id": stage,
                    "executor": executor,
                    "status": status,
                    "outcome": outcome,
                    "outputs": outputs,
                }
                session.add(Step(run_id=ids[n], started_at=at, **step))
        await session.commit()

    runs = {t["id"]: t["last_run"] for t in (await client.get(TASKS)).json() if t["last_run"]}

    where = {i: (r["stage"]["label"], r["waiting_for"]) for i, r in runs.items()}
    assert where == {
        "1": ("Implementing", None),
        "3": ("wait_for_review", "review"),
        "5": ("needs_human", "gate"),
        "6": ("Implementing", None),
    }
