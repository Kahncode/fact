"""
The Tasks page's API against the fake GitHub: the list from the mirror with the queue, a task's detail, Mark ready, Release.
"""

# ruff: noqa: F811 - fixtures imported from project_tasks_env by name
from datetime import timedelta

from fact.core.models import Run, Step
from fastapi import FastAPI
from httpx import AsyncClient
from issues_env import PROJECT
from mirror_github import MirrorGitHub
from mirror_rows import changed_since
from project_tasks_env import NEEDS_HUMAN, PLANNED, READY, T0, TASKS, _add_run, _mirror, github, settings  # noqa: F401 - fixtures
from scheduler_env import connect_runner


async def test_each_open_task_gets_its_state_and_place_in_the_queue(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    await _mirror(app, github)
    await connect_runner(app.state, f"{PROJECT}/local")
    await _add_run(
        client, 1, "gh:acme/app#6", trigger="plan"
    )  # a chat's: it runs nothing of the task, whose state stays
    failed = await _add_run(client, 2, "gh:acme/app#1", status="finished", outcome="failed")  # ended: not running
    pr = {"repo": "acme/app", "number": 9, "url": "https://github.test/acme/app/pull/9"}
    change_set = {"output_type": "change_set", "state": "closed", "data": {"prs": [pr]}}
    await client.put(f"/api/v1/runs/{failed}/outputs/change_set", json=change_set)

    tasks = (await client.get(TASKS)).json()["tasks"]

    states = {t["key"].removeprefix("gh:acme/app"): (t["state"], t["blocked_by"]) for t in tasks}
    assert states == {
        "#1": ("ready", []),
        "#3": ("blocked", ["gh:acme/app#4"]),
        "#4": ("planned", []),
        "#5": ("needs_human", []),
        "#6": ("ready", []),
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
    assert places == [  # the order the page lists them: the queue in start order, held, not ready
        ("1", "next", 1, None),
        ("6", "next", 2, None),
        ("3", "held", None, "dependency"),
        ("5", "held", None, "needs_human"),
        ("11", "held", None, "parent"),
        ("4", "not_ready", None, None),
        ("10", "not_ready", None, None),
        ("12", "not_ready", None, None),
    ]


async def test_filters_narrow_the_list(app: FastAPI, client: AsyncClient, github: MirrorGitHub) -> None:
    await _mirror(app, github)

    async def keys(**params: str) -> list[str]:
        return sorted(t["id"] for t in (await client.get(TASKS, params=params)).json()["tasks"])

    assert await keys(state="blocked") == ["11", "3"]
    assert await keys(type="bug") == ["1"]
    assert await keys(priority="medium", complexity="standard", state="planned") == ["10", "4"]
    assert await keys(text="ISSUE 5") == ["5"]
    assert await keys(shown_state="ready") == ["1", "11", "3", "6"]  # what holds a ready task is its detail
    assert await keys(shown_state="done", scope="closed") == ["2"]
    assert (await client.get(f"/api/v1/projects/{PROJECT}/task-labels")).json() == sorted(
        {"fact:idea", NEEDS_HUMAN, PLANNED, READY, "type:bug"}
    )
    assert await keys(scope="closed") == ["2"]
    assert len(await keys(scope="all")) == 9  # noqa: PLR2004 - the 8 open ones and the closed one
    closed = (await client.get(TASKS, params={"scope": "closed"})).json()["tasks"][0]
    assert (closed["state"], closed["queue"], closed["position"]) == ("closed", None, None)
    assert (await client.get(TASKS, params={"state": "nope"})).status_code == 422  # noqa: PLR2004
    assert (await client.get("/api/v1/projects/nope/tasks")).status_code == 404  # noqa: PLR2004


async def test_closed_since_lists_the_tasks_closed_in_the_window(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    github.issues[2].closed = 60  # closed 2026-11-01T01:00Z, as completed
    github.add(8, READY, state="closed", reason="not_planned", closed=600)
    await _mirror(app, github)
    await changed_since(app)  # closed since the project joined
    await _mirror(app, github)

    async def closed(since: str) -> list[tuple[str, str, str]]:
        found = (await client.get(TASKS, params={"scope": "closed", "closed_since": since})).json()["tasks"]
        return sorted((t["id"], t["close_reason"], t["closed_at"]) for t in found)

    assert await closed("2026-11-01T05:00:00Z") == [("8", "not_planned", "2026-11-01T10:00:00Z")]
    assert [t[0] for t in await closed("2026-11-01T01:00:00")] == ["2", "8"]  # naive reads as UTC
    assert await closed("2026-11-02T00:00:00Z") == []


async def test_closed_tasks_come_newest_closed_first_in_pages(
    app: FastAPI, client: AsyncClient, github: MirrorGitHub
) -> None:
    github.issues[2].closed = 60
    github.add(8, READY, "area:ui", state="closed", reason="completed", closed=600)
    github.add(9, "type:human", "fact:needs-human", state="closed", reason="completed", closed=300)
    await _mirror(app, github)
    await changed_since(app)  # closed since the project joined
    await _mirror(app, github)

    async def ids(**params: str | int) -> list[str]:
        return [t["id"] for t in (await client.get(TASKS, params={"scope": "closed", **params})).json()["tasks"]]

    assert await ids() == ["8", "9", "2"]
    assert await ids(type="human") == ["9"]
    assert "9" not in await ids(type="feature")  # what a task without a work type reads as
    assert await ids(limit=2) == ["8", "9"]
    assert await ids(limit=2, offset=2) == ["2"]
    assert await ids(label="AREA:UI") == ["8"]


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

    totals = {t["id"]: t["totals"] for t in (await client.get(TASKS)).json()["tasks"]}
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

    tasks = {t["id"]: t for t in (await client.get(TASKS)).json()["tasks"] if t["queue"] == "held"}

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
            [("implement", "agent", "finished", "passed", None), ("wait_for_review", "gate", "waiting", None, None)],
        ),
        5: ("waiting", [("needs_human", "gate", "waiting", None, None)]),
        6: ("waiting", [("implement", "agent", "finished", "failed_error", None)]),  # between steps: no wait
        12: (
            "waiting",
            [
                (
                    "wait_for_review",
                    "gate",
                    "waiting",
                    None,
                    {
                        "details": {
                            "awaiting_approval": [{"check": "plan", "environment": "prod", "url": "u", "pr": "p"}]
                        }
                    },
                )
            ],
        ),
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

    runs = {t["id"]: t["last_run"] for t in (await client.get(TASKS)).json()["tasks"] if t["last_run"]}

    where = {i: (r["stage"]["label"], r["waiting_for"]) for i, r in runs.items()}
    assert where == {
        "1": ("Implementing", None),
        "3": ("wait_for_review", "review"),
        "5": ("needs_human", "gate"),
        "6": ("Implementing", None),
        "12": ("wait_for_review", "deployment"),
    }
