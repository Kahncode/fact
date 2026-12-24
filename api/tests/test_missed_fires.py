"""Which scheduled tasks a resume makes due (`fact.api.missed_fires`): those whose cron fired since the pause."""

from datetime import UTC, datetime

import pytest
from fact.api.mirror import store
from fact.api.missed_fires import mark_missed
from fact.api.schedule_switch import switch_schedule
from fact.core.enums import RunStatus
from fact.core.models import Project, Run
from fact.core.task_mirror_models import MirroredTask
from fastapi import FastAPI

KEY = "fact:p/nightly"
CRON = "0 3 * * *"


def _at(day: int, hour: int) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=UTC)


PAUSED = _at(1, 12)


@pytest.mark.parametrize(
    ("task", "ran", "resumed", "due"),
    [
        ({}, None, _at(2, 2), None),  # it did not fire meanwhile
        ({}, None, _at(4, 12), _at(2, 3)),  # three fires, due once: since the first
        ({"due_since": _at(1, 3)}, None, _at(4, 12), _at(1, 3)),  # due already when paused
        ({}, _at(2, 10), _at(2, 12), None),  # a run by hand consumed the fire before it
        ({}, _at(2, 10), _at(3, 12), _at(3, 3)),  # and not the one after it
        ({"created_at": _at(2, 10)}, None, _at(2, 12), None),  # its file came after the fire
        ({"labels": ["fact:planned"]}, None, _at(4, 12), None),  # switched off
        ({"switched_on_at": _at(2, 10)}, None, _at(2, 12), None),  # off at the fire, on again before the resume
        ({"switched_on_at": _at(2, 10)}, None, _at(3, 12), _at(3, 3)),  # and on at the next one
        ({"state": "closed"}, None, _at(4, 12), None),  # its file is gone
    ],
)
async def test_a_resume_makes_due_once_each_task_that_missed_a_fire(
    app: FastAPI, task: dict[str, object], ran: datetime | None, resumed: datetime, due: datetime | None
) -> None:
    async with app.state.sessions() as session:
        project = Project(name="p", home_repo="o/p", paused=True, paused_at=PAUSED)
        session.add(project)
        await session.flush()
        session.add(MirroredTask(**{"key": KEY, "project": "p", "cron": CRON, "created_at": _at(1, 0), **task}))
        if ran is not None:
            run = Run(workflow_id="run-1", project_id=project.id, task_key=KEY, workflow_type="standard")
            run.status, run.created_at, run.started_at = RunStatus.FINISHED, ran, ran
            session.add(run)
        await session.flush()

        await mark_missed(session, project, resumed)
        await session.commit()

        row = await store.find(session, KEY)
    assert row is not None
    assert row.due_since == due


@pytest.mark.parametrize("off", [True, False])
async def test_only_a_task_that_was_off_forgets_the_fires_before_it_is_switched_on(app: FastAPI, *, off: bool) -> None:
    labels = ["fact:planned"] if off else []
    async with app.state.sessions() as session:
        project = Project(name="p", home_repo="o/p", paused=True, paused_at=PAUSED)
        row = MirroredTask(key=KEY, project="p", cron=CRON, created_at=_at(1, 0), labels=labels)
        session.add_all([project, row])
        await session.flush()

        await switch_schedule(session, "p", KEY, on=True)
        assert row.switched_on_at is None or off
        await mark_missed(session, project, row.switched_on_at or _at(4, 12))

        assert row.due_since == (None if off else _at(2, 3))
