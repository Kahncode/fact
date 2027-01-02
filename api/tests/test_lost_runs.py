"""
The foreman records a run whose workflow Temporal no longer has as `stopped` (reason `lost`), and restarts its task.

acme's issues on pool `local`; Temporal is a fake whose `errors` say what describing a workflow raises.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fact.api.foreman import closed_runs
from fact.api.foreman.lost_runs import LOST_HEADING
from fact.api.planning_sessions import latest_draft
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.holds import NEEDS_HUMAN
from fact.core.models import Notification, Run
from fact.core.recovery_models import LostRun
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import RunInput
from fastapi import FastAPI
from mirror_github import FakeApp, MirrorGitHub
from pass_env import pass_projects, sync_pass
from scheduler_env import FakeTemporal, connect_runner, write_config
from sqlalchemy import select, update
from starlette.datastructures import State
from task_repo import PROJECT
from temporalio.service import RPCError, RPCStatusCode

POOL = "acme/local"  # acme's own pool
LOST, RESTART = "run-gh-acme-app-4-1", "run-gh-acme-app-4-2"


def _not_found() -> RPCError:
    return RPCError("workflow not found", RPCStatusCode.NOT_FOUND, b"")


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home, pool_cap=1)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    return app.state.temporal


async def _running(app: FastAPI, run_id: str | None = None, **values: object) -> str:
    """Show a run (the pool's next start, or `run_id`) `running` and created 30 minutes ago; return its id."""
    if run_id is None:
        run_id = (await start_next(app.state, PROJECT)).started[0].run_id
    created = datetime.now(UTC) - timedelta(minutes=30)
    async with app.state.sessions() as session:
        values = {"status": RunStatus.RUNNING, "created_at": created, "started_at": created, **values}
        await session.execute(update(Run).where(Run.id == run_id).values(**values))
        await session.commit()
    return run_id


async def _runs(app: FastAPI) -> dict[str, Run]:
    async with app.state.sessions() as session:
        return {run.workflow_id: run for run in await session.scalars(select(Run))}


async def _lost(app: FastAPI, run_id: str) -> LostRun:
    async with app.state.sessions() as session:
        lost = await session.get(LostRun, run_id)
        assert lost is not None
        return lost


async def test_a_lost_run_is_stopped_and_its_task_restarted_told_of_it_as_the_factorys_start(
    app: FastAPI, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    run_id = await _running(app)
    async with app.state.sessions() as session, session.begin():
        lost = await session.get(Run, run_id)
        ended = {"status": RunStatus.FINISHED, "outcome": RunOutcome.STOPPED, "handoff_note": "stopped at review"}
        same = {"project_id": lost.project_id, "task_key": lost.task_key, "workflow_type": lost.workflow_type}
        at = lost.created_at - timedelta(days=1)
        session.add(Run(workflow_id="run-before", created_at=at, started_at=at, **same, **ended))
    acme_github.issues[4].body = "Depends on #6."  # unfinished meanwhile: the restart overrides it
    temporal.errors[LOST] = _not_found()

    report = await pass_projects(app.state, None, Deadline(60))

    runs = await _runs(app)
    lost, restart = runs[LOST], runs[RESTART]
    assert (lost.status, lost.outcome, lost.holds_slot) == (RunStatus.FINISHED, RunOutcome.STOPPED, False)
    assert (restart.trigger, restart.started_by) == (
        RunTrigger.RESTART,
        "scheduler",
    )  # so a pause and the budget hold it
    assert (await _lost(app, run_id)).restart_run_id == restart.id
    assert NEEDS_HUMAN not in acme_github.issues[4].labels
    assert report.reconciled == [LOST]
    assert temporal.started == [LOST, RESTART]  # the pool's one slot went to the restart, not to #5
    assert temporal.signals == [(RESTART, "slot_granted")]
    assert temporal.routed[-1].trigger == "restart"  # routed again, as a restart
    spec = temporal.inputs[RESTART][1]
    assert isinstance(spec, RunInput)
    assert spec.handoff_run_id == run_id  # in its agent sessions' task block
    async with app.state.sessions() as session:
        note = await session.scalar(select(Run.handoff_note).where(Run.id == run_id))
    assert note is not None
    assert note.startswith(LOST_HEADING)
    assert f"`{run_id}`" in note
    assert "Its work is on the task branch" in note
    assert "stopped at review" in note  # the note of the run before it


async def test_a_lost_planning_run_keeps_its_draft_and_starts_nothing(app: FastAPI, temporal: FakeTemporal) -> None:
    run_id = await _running(app)
    await _running(app, run_id, trigger=RunTrigger.PLAN)
    temporal.errors[LOST] = _not_found()

    await pass_projects(app.state, None, Deadline(60))

    runs = await _runs(app)
    assert runs[LOST].outcome == RunOutcome.STOPPED
    assert RunTrigger.RESTART not in {run.trigger for run in runs.values()}  # only the scheduler may take the task
    async with app.state.sessions() as session:
        notifications = (await session.scalars(select(Notification).where(Notification.run_id == run_id))).all()
        draft = await latest_draft(session, runs[LOST].project_id, runs[LOST].task_key)
    assert notifications == []  # the draft waits in Chats, notifying no one
    assert draft is not None
    assert draft.run.id == run_id  # a message resumes it
    assert (await _lost(app, run_id)).restart_run_id is None


async def test_a_lost_run_of_a_closed_task_starts_nothing(
    app: FastAPI, temporal: FakeTemporal, acme_github: MirrorGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = await _running(app)
    acme_github.issues[4].state, acme_github.issues[4].reason = "closed", "completed"
    temporal.errors[LOST] = _not_found()
    ended: list[str] = []
    run_ended = closed_runs.run_ended

    async def _ended(state: State, project: str, task_key: str) -> None:
        ended.append(task_key)
        await run_ended(state, project, task_key)

    monkeypatch.setattr(closed_runs, "run_ended", _ended)

    report = await pass_projects(app.state, None, Deadline(60))

    assert (report.reconciled, ended) == ([LOST], ["gh:acme/app#4"])  # the refusal stops neither

    runs = await _runs(app)
    assert runs[LOST].outcome == RunOutcome.STOPPED
    assert RESTART not in runs
    lost = await _lost(app, run_id)
    assert lost.restart_run_id is None
    assert lost.note is not None
    assert "closed" in lost.note


async def test_a_lost_restart_is_held_and_not_restarted_again(
    app: FastAPI, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    await _running(app)
    temporal.errors[LOST] = _not_found()
    await pass_projects(app.state, None, Deadline(60))
    restart_id = await _running(app, (await _runs(app))[RESTART].id)
    temporal.errors[RESTART] = _not_found()

    await pass_projects(app.state, None, Deadline(60))

    runs = await _runs(app)
    assert runs[RESTART].outcome == RunOutcome.STOPPED
    assert "run-gh-acme-app-4-3" not in runs
    assert (await _lost(app, restart_id)).restart_run_id is None
    assert NEEDS_HUMAN in acme_github.issues[4].labels  # held as a stopped run's task is


async def test_a_temporal_error_other_than_not_found_leaves_the_run_open(app: FastAPI, temporal: FakeTemporal) -> None:
    run_id = await _running(app)
    temporal.errors[LOST] = RPCError("unavailable", RPCStatusCode.UNAVAILABLE, b"")

    report = await pass_projects(app.state, None, Deadline(60))

    run = (await _runs(app))[LOST]
    assert (run.status, run.outcome, run.holds_slot) == (RunStatus.RUNNING, None, True)
    async with app.state.sessions() as session:
        assert await session.get(LostRun, run_id) is None
    assert (report.reconciled, temporal.started) == ([], [LOST])
