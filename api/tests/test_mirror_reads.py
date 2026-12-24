"""
`start_next` reads the mirror narrowly (`fact.api.mirror.reads`): a page of candidates at a time, and their ancestors.

Regression: it once read every row of the mirror, every closed task of every project included, on each pass and each
Tasks page view, which crossed the hosted database's egress quota.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fact.api.candidates import CANDIDATES, PAGE, candidates, ready_tasks
from fact.api.mirror.issue import TRUSTED, UNTRUSTED
from fact.api.pools import Member
from fact.core.scheduler import Hold
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import event

PROJECT = "fact"
READY = ["Fact:Ready"]  # labels compare case-insensitively
EPIC = "gh:fact/app#100"


def _issue(number: int, *, project: str = PROJECT, labels: list[str] = READY, **fields: object) -> MirroredTask:
    defaults = {"state": "open", "trust": TRUSTED, "work_type": "feature", "body": "x" * 4000}
    return MirroredTask(key=f"gh:fact/app#{number}", project=project, labels=labels, **(defaults | fields))


@contextmanager
def loaded_keys() -> Iterator[set[str]]:
    """Collect the key of every mirror row the database returns while it is open."""
    keys: set[str] = set()

    def record(row: MirroredTask, _context: object) -> None:
        keys.add(row.key)

    event.listen(MirroredTask, "load", record)
    try:
        yield keys
    finally:
        event.remove(MirroredTask, "load", record)


async def _candidates(app: FastAPI, rows: list[MirroredTask]) -> tuple[list[str], set[str]]:
    """Mirror `rows`, then return the ids `candidates` offers and the keys of the rows it read."""
    async with app.state.sessions() as session:
        session.add_all(rows)
        await session.commit()
    async with app.state.sessions() as session:
        with loaded_keys() as keys:
            found = await candidates(app.state.settings, session, Member(project=PROJECT))
    return [t.task_id for t in found], keys


@pytest.mark.parametrize(("grandparent_labels", "offered"), [(READY, ["1", "2"]), (["fact:planned"], [])])
async def test_a_parent_not_ready_holds_every_generation_below_it(
    app: FastAPI, grandparent_labels: list[str], offered: list[str]
) -> None:
    noise = [
        _issue(10, state="closed"),
        _issue(11, labels=["fact:planned"]),
        _issue(12, project="other"),
        _issue(13, minimal=True),
    ]
    epic = _issue(3, labels=grandparent_labels, sub_issues=["gh:fact/app#2"], work_type=None)
    rows = [epic, _issue(2, parent="gh:fact/app#3"), _issue(1, parent="gh:fact/app#2"), *noise]

    ids, keys = await _candidates(app, rows)

    assert ids == offered
    assert keys == {"gh:fact/app#1", "gh:fact/app#2", "gh:fact/app#3"}  # the noise is never read


async def test_what_holds_a_task_by_itself_is_never_read(app: FastAPI, client: AsyncClient) -> None:
    for n, finished in [(5, False), (6, True)]:
        body = {"workflow_id": f"run-{n}", "project": PROJECT, "task_key": f"gh:fact/app#{n}", "workflow_type": "x"}
        run = (await client.post("/api/v1/run-records", json={**body, "trigger": "manual"})).json()
        if finished:
            done = {"status": "finished", "outcome": "succeeded", "ended_at": "2026-12-01T00:00:00Z"}
            (await client.patch(f"/api/v1/runs/{run['id']}", json=done)).raise_for_status()
    rows = [
        _issue(1),
        _issue(2, labels=[*READY, "FACT:NEEDS-HUMAN"]),
        _issue(3, waiting_on=["gh:fact/app#9"]),
        _issue(4, trust=UNTRUSTED),
        _issue(5),  # its run is queued
        _issue(6),  # its run finished
    ]

    ids, keys = await _candidates(app, rows)

    assert ids == ["1", "6"]
    assert keys == {"gh:fact/app#1", "gh:fact/app#6"}


async def test_many_ready_tasks_are_read_a_page_at_a_time(app: FastAPI) -> None:
    held = [_issue(n, parent=EPIC) for n in range(1, 26)]  # a parent not ready holds them: SQL cannot tell
    free = [_issue(n) for n in range(26, 60)]
    urgent = _issue(60, priority="urgent")
    epic = _issue(100, labels=["fact:planned"], sub_issues=[r.key for r in held], work_type=None)

    ids, keys = await _candidates(app, [*held, *free, urgent, epic])

    # the urgent task first, then issue order past the held ones; two pages read, not the sixty tasks
    assert ids == ["60", *[str(n) for n in range(26, 26 + CANDIDATES - 1)]]
    assert len(keys) == 2 * PAGE + 1  # and the epic, as their ancestor


async def test_a_blocker_is_ordered_by_its_own_priority_not_by_what_waits_on_it(app: FastAPI) -> None:
    blocker = _issue(1, priority="low")
    urgent = _issue(2, priority="urgent", blockers=[blocker.key], waiting_on=[blocker.key])
    internal = MirroredTask(key="fact:fact/tidy", project=PROJECT, state="open", priority="medium")

    ids, _ = await _candidates(app, [internal, blocker, urgent, _issue(3, priority="medium")])
    async with app.state.sessions() as session:
        preview = await ready_tasks(app.state.settings, session, [Member(project=PROJECT)])

    assert ids == ["3", "tidy", "1"]
    assert [(t.task_id, t.hold) for t in preview.tasks] == [
        ("2", Hold.DEPENDENCY),
        ("3", None),
        ("tidy", None),
        ("1", None),
    ]
