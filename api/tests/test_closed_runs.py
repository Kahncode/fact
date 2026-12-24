"""
The task sync records the end of a run still open in the database whose Temporal workflow already closed.

acme's issues on pool `local`; Temporal is a fake whose `closed` says how each workflow ended (any other is open).
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from analytics_stub import StubPostHog
from fact.api.analytics import AnalyticsEvent
from fact.api.scheduler import start_next
from fact.api.sync.budget import Deadline
from fact.api.sync.full_pass import sync_and_start
from fact.api.sync.run import sync_pass
from fact.core.enums import ChangeSetState, MergeReview, RunOutcome, RunStatus
from fact.core.models import Notification, Run, RunOutputRow
from fact.core.run_output_keys import change_set_output
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fact.core.types import PRRef, RunResult
from fastapi import FastAPI
from mirror_github import FakeApp, MirrorGitHub
from scheduler_env import Closed, FakeTemporal, connect_runner, write_config
from sqlalchemy import select, update
from task_repo import PROJECT
from temporalio.client import WorkflowExecutionStatus

POOL = "acme/local"  # acme's own pool
FIRST, NEXT = "run-gh-acme-app-4-1", "run-gh-acme-app-5-1"  # the first two in start order
CLOSED_AT = datetime(2026, 11, 29, 3, 0, tzinfo=UTC)
PR = PRRef(repo="acme/app", number=7, url="https://github.com/acme/app/pull/7", head_sha="abc")


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout, pool_cap=1)))
    reset_settings()
    yield Settings()
    reset_settings()


@pytest.fixture
async def temporal(app: FastAPI, acme_app: FakeApp) -> FakeTemporal:
    await sync_pass(app.state.settings, app.state.sessions, acme_app, Deadline(60))  # type: ignore[arg-type]
    app.state.temporal = FakeTemporal()
    await connect_runner(app.state)
    return app.state.temporal


async def _running(app: FastAPI, age: timedelta = timedelta(minutes=30)) -> str:
    """Start the pool's next task and show its run `running`, created `age` ago; return its run id."""
    started = (await start_next(app.state, PROJECT)).started[0]
    async with app.state.sessions() as session:
        created = datetime.now(UTC) - age
        values = {"status": RunStatus.RUNNING, "created_at": created, "started_at": created}
        await session.execute(update(Run).where(Run.id == started.run_id).values(**values))
        await session.commit()
    return started.run_id


async def _run(app: FastAPI, run_id: str) -> Run:
    async with app.state.sessions() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return run


async def test_a_run_whose_workflow_succeeded_is_recorded_finished_and_its_slot_used_in_the_same_pass(
    app: FastAPI, temporal: FakeTemporal, acme_github: MirrorGitHub
) -> None:
    run_id = await _running(app)
    acme_github.issues[4].state, acme_github.issues[4].reason = "closed", "completed"  # its PR merged
    result = RunResult(outcome=RunOutcome.SUCCEEDED, outputs=[change_set_output([PR], ChangeSetState.MERGED)])
    temporal.closed[FIRST] = Closed(WorkflowExecutionStatus.COMPLETED, CLOSED_AT, result)

    report = await sync_and_start(app.state, None, Deadline(60))

    run = await _run(app, run_id)
    assert (run.status, run.outcome, run.holds_slot) == (RunStatus.FINISHED, RunOutcome.SUCCEEDED, False)
    assert run.ended_at is not None
    assert run.ended_at.replace(tzinfo=UTC) == CLOSED_AT
    async with app.state.sessions() as session:
        outputs = (await session.scalars(select(RunOutputRow).where(RunOutputRow.run_id == run_id))).all()
    assert [(o.key, o.state, o.url) for o in outputs] == [("change_set", "merged", PR.url)]
    assert report.reconciled == [FIRST]
    assert temporal.described == [("fact-acme", FIRST)]  # read in its project's namespace
    assert temporal.started == [FIRST, NEXT]  # the freed slot went to the next task within the pass


async def test_a_run_whose_workflow_was_terminated_is_recorded_as_a_forced_stop(
    app: FastAPI, temporal: FakeTemporal
) -> None:
    run_id = await _running(app)
    temporal.closed[FIRST] = Closed(WorkflowExecutionStatus.TERMINATED, CLOSED_AT)

    report = await sync_and_start(app.state, None, Deadline(60))

    run = await _run(app, run_id)
    assert (run.status, run.outcome, run.holds_slot) == (RunStatus.FINISHED, RunOutcome.STOPPED, False)
    assert run.ended_at is not None
    assert run.ended_at.replace(tzinfo=UTC) == CLOSED_AT
    async with app.state.sessions() as session:
        notification_types = (
            await session.scalars(select(Notification.notification_type).where(Notification.run_id == run_id))
        ).all()
    assert list(notification_types) == []  # a person ended it: the hold sends no `task_held`
    assert report.reconciled == [FIRST]


@pytest.mark.parametrize(
    ("closed", "age"),
    [
        (None, timedelta(minutes=30)),  # still open in Temporal
        (WorkflowExecutionStatus.COMPLETED, timedelta(minutes=1)),  # within the grace period
    ],
)
async def test_an_open_or_young_run_is_left_alone(
    app: FastAPI, temporal: FakeTemporal, closed: WorkflowExecutionStatus | None, age: timedelta
) -> None:
    run_id = await _running(app, age)
    if closed is not None:
        temporal.closed[FIRST] = Closed(closed, CLOSED_AT, RunResult(outcome=RunOutcome.SUCCEEDED))

    report = await sync_and_start(app.state, None, Deadline(60))

    assert (await _run(app, run_id)).status == RunStatus.RUNNING
    assert (report.reconciled, temporal.started) == ([], [FIRST])


async def test_the_scheduler_s_run_recorded_ended_by_the_sync_sends_its_events_with_no_person(
    app: FastAPI, temporal: FakeTemporal, posthog: StubPostHog
) -> None:
    run_id = await _running(app)
    result = RunResult(
        outcome=RunOutcome.SUCCEEDED,
        outputs=[change_set_output([PR], ChangeSetState.MERGED, merge_review=MergeReview.AUTO_MERGED)],
    )
    temporal.closed[FIRST] = Closed(WorkflowExecutionStatus.COMPLETED, CLOSED_AT, result)

    await sync_and_start(app.state, None, Deadline(60))

    run = await _run(app, run_id)
    group = {"project": str(run.project_id)}
    started = posthog.of(AnalyticsEvent.RUN_STARTED)[0]
    assert (started.person, started.groups, started.properties["trigger"]) == (None, group, "scheduler")
    ended = posthog.one(AnalyticsEvent.RUN_ENDED)
    assert (ended.person, ended.groups) == (None, group)
    assert {k: ended.properties[k] for k in ("run_id", "outcome", "trigger", "merge_review", "cost_bucket")} == {
        "run_id": run_id,
        "outcome": "succeeded",
        "trigger": "scheduler",
        "merge_review": "auto_merged",
        "cost_bucket": "none",
    }
    assert isinstance(ended.properties["wall_seconds"], int)
    merged = posthog.one(AnalyticsEvent.CHANGE_SET_MERGED)
    assert (merged.person, merged.groups, merged.properties["merge_review"]) == (None, group, "auto_merged")
