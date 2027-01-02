"""Each state's SQL (`fact.api.mirror.conditions`, `fact.api.task_groups`) decides what Python does over the same rows."""

from typing import Any

import pytest
from fact.api.mirror.issue import TRUSTED
from fact.core.models import Project, Run, Step
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks import TaskState
from fastapi import FastAPI
from httpx import AsyncClient
from mirror_rows import settle_all
from sqlalchemy import select

PROJECT = "fact"
TASKS = f"/api/v1/projects/{PROJECT}/tasks"
READY, PLANNED, IDEA, HELD, HUMAN = "Fact:Ready", "fact:planned", "fact:idea", "fact:needs-human", "type:human"

# key: (the row's fields, its state, the state the UI shows, its group in the queue); a bare number is an issue
Case = tuple[dict[str, Any], str, str, str | None]
CASES: dict[str, Case] = {
    "1": ({"labels": [READY]}, "ready", "ready", "next"),
    "2": ({"labels": [PLANNED]}, "planned", "planned", None),
    "3": ({"labels": [READY], "parent": "2"}, "blocked", "ready", "parent_not_ready"),
    "4": ({"labels": [READY], "blockers": ["2"]}, "blocked", "ready", "waiting"),
    "5": ({"labels": [READY], "blockers": ["6"]}, "blocked", "ready", "waiting"),  # not planned is not done
    "6": ({"labels": [READY], "state": "closed", "close_reason": "not_planned"}, "closed", "dropped", None),
    "7": ({"labels": [READY, HELD], "blockers": ["2"]}, "needs_human", "needs_you", "needs_you"),
    "8": ({"labels": [PLANNED, HELD]}, "needs_human", "needs_you", None),
    "9": ({"labels": [IDEA, READY]}, "ready", "ready", "next"),  # ready wins
    "23": ({"labels": [PLANNED, IDEA]}, "idea", "idea", None),  # then idea
    "24": ({"labels": [HUMAN, IDEA, READY]}, "idea", "idea", None),  # a human task is never ready
    "10": ({"labels": [HUMAN, HELD, READY], "blockers": ["2"]}, "planned", "planned", None),  # not due yet
    "11": ({"labels": [HUMAN, HELD], "blockers": ["6"]}, "needs_human", "needs_you", None),  # due: its blocker closed
    "12": ({"labels": [HUMAN, HELD], "parent": "2"}, "planned", "planned", None),
    "13": ({"labels": [READY], "trust": None}, "ready", "ready", "not_started"),
    "14": ({"labels": [READY], "sub_issues": ["15"]}, "blocked", "ready", "open_sub_issues"),
    "15": ({"labels": [PLANNED], "parent": "14"}, "planned", "planned", None),
    "16": ({"labels": [READY]}, "running", "running", "running"),
    "17": ({"labels": [READY, HELD]}, "needs_human", "needs_you", "needs_you"),  # a chat never releases a hold
    "18": ({"labels": [PLANNED]}, "planned", "planning", None),  # a chat alone runs nothing of the task
    "30": ({"labels": [READY]}, "running", "running", "running"),  # its work, whatever chat is open
    "19": ({"labels": [READY]}, "running", "needs_you", "asking"),
    "20": ({"labels": [READY]}, "running", "in_review", "running"),
    "21": ({"labels": [READY]}, "ready", "needs_you", "needs_you"),  # at the failure cap
    "22": ({"labels": [READY], "state": "closed", "close_reason": "completed"}, "closed", "done", None),
    "25": ({"labels": [READY], "hidden_blocker": True}, "blocked", "ready", "waiting"),
    "26": ({"labels": [READY], "parent": "25"}, "blocked", "ready", "waiting"),  # an ancestor's blocker holds it
    "27": ({"labels": [READY], "hidden_sub_issue": True}, "blocked", "ready", "waiting"),
    "28": ({"labels": [READY], "parent": "27"}, "ready", "ready", "next"),  # an ancestor's sub-issue does not
    "29": ({"labels": [HUMAN, HELD], "hidden_blocker": True}, "planned", "planned", None),
    "nightly": ({"cron": "0 4 * * *"}, "planned", "ready", None),  # between its fires
    "off": ({"cron": "0 4 * * *", "labels": [PLANNED]}, "planned", "planned", None),
    "created-1": ({}, "ready", "ready", "next"),
    "plan-weekly": ({}, "ready", "ready", "next"),  # named as a session task is, but for its number
    "plan-3": ({}, "planned", "planned", None),
}
# issue: its runs' (trigger, status, outcome), oldest first, and the open step of the last one
RUNS: dict[str, tuple[list[tuple[str, str, str | None]], tuple[str, str] | None]] = {
    "16": ([("manual", "running", None)], None),
    "17": ([("plan", "running", None)], None),
    "18": ([("plan", "running", None)], None),
    "30": ([("manual", "running", None), ("plan", "running", None)], None),
    "19": ([("manual", "waiting", None)], ("approve", "gate")),
    "20": ([("manual", "waiting", None)], ("wait_for_review", "gate")),
    "21": ([("scheduler", "finished", "failed")] * 3, None),
}


def _key(name: str) -> str:
    return f"gh:fact/app#{name}" if name.isdigit() else f"fact:{PROJECT}/{name}"


def _row(name: str, fields: dict[str, Any]) -> MirroredTask:
    values = {"title": name, "state": "open", "labels": [], "work_type": "feature", "trust": TRUSTED} | fields
    for field in ("sub_issues", "blockers", "depends_on"):
        values[field] = [_key(k) for k in values.get(field, [])]
    values["parent"] = _key(values["parent"]) if "parent" in values else None
    return MirroredTask(key=_key(name), project=PROJECT, waiting_on=[], **values)


@pytest.fixture
async def rows(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        project_id = await session.scalar(select(Project.id).where(Project.name == PROJECT))
        session.add_all(_row(name, fields) for name, (fields, *_) in CASES.items())
        await settle_all(session)
        for name, (runs, step) in RUNS.items():
            for n, (trigger, status, outcome) in enumerate(runs):
                run = Run(workflow_id=f"{name}-{n}", project_id=project_id, task_key=_key(name), workflow_type="x")
                run.trigger, run.status, run.outcome = trigger, status, outcome
                run.started_at = run.created_at
                session.add(run)
                await session.flush()
                run.started_at = run.created_at
            if step is not None:
                session.add(Step(run_id=run.id, stage_id=step[0], executor=step[1], status="waiting"))
        await session.commit()


async def _names(client: AsyncClient, **params: str) -> dict[str, dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    while True:  # page after page
        response = await client.get(TASKS, params={**params, "offset": str(len(tasks))})
        assert response.status_code == 200, response.text  # noqa: PLR2004
        page = response.json()
        tasks += page["tasks"]
        if not page["tasks"] or len(tasks) == page["total"]:
            break
    assert page["total"] == len(tasks)
    return {t["title"]: t for t in tasks}


@pytest.mark.usefixtures("rows")
async def test_each_filter_keeps_the_tasks_python_puts_in_that_state(client: AsyncClient) -> None:
    listed = await _names(client, scope="all")

    assert {name: task["state"] for name, task in listed.items()} == {n: case[1] for n, case in CASES.items()}
    for state in TaskState:
        found = await _names(client, scope="all", state=state)
        assert set(found) == {name for name, task in listed.items() if task["state"] == state}, state
    for column, param in ((2, "shown_state"), (3, "queue_group")):
        for value in sorted({str(case[column]) for case in CASES.values() if case[column]}):
            found = await _names(client, scope="all", **{param: value})
            assert set(found) == {name for name, case in CASES.items() if case[column] == value}, value
