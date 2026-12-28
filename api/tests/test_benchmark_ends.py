"""
How a benchmark run's end is recorded when its workflow never says: no live run starts, and nothing is left held.

acme's issues are held, so only benchmark runs start (`benchmark_env`).
"""

# ruff: noqa: F811 - the tests take the fixtures imported from benchmark_env by name

from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from benchmark_env import (
    URL,
    add_tasks,
    benchmark_runs,
    end_run,
    fill_through,
    hold_issues,
    make_current,
    settings,  # noqa: F401 - fixture
    temporal,  # noqa: F401 - fixture
)
from fact.api.foreman.closed_runs import record_closed_runs
from fact.api.mirror import store
from fact.core.enums import RunOutcome
from fact.core.models import Run
from fact.core.recovery_models import LostRun
from fastapi import FastAPI
from httpx import AsyncClient
from scheduler_env import Closed, FakeTemporal
from sqlalchemy import select
from task_repo import PROJECT
from temporalio.client import WorkflowExecutionStatus
from temporalio.service import RPCError, RPCStatusCode


async def test_a_lost_benchmark_run_starts_no_live_run_and_counts_as_no_repetition(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await hold_issues(app)
    keys = await add_tasks(client, 1)
    await make_current(app, client, "cfg-1")
    [lost] = benchmark_runs(temporal)
    async with app.state.sessions() as session:
        run = await session.get(Run, lost.run_id)
        assert run is not None
        run.created_at = run.started_at = datetime.now(UTC) - timedelta(minutes=30)
        workflow_id = run.workflow_id
        await session.commit()
    temporal.errors[workflow_id] = RPCError("workflow not found", RPCStatusCode.NOT_FOUND, b"")

    assert await record_closed_runs(app.state, PROJECT) == [workflow_id]
    await fill_through(client, temporal, "cfg-1", ended=(lost,))

    async with app.state.sessions() as session:
        run = await session.get(Run, lost.run_id)
        record = await session.get(LostRun, lost.run_id)
        live = list(await session.scalars(select(Run).where(Run.task_key == keys[0], Run.dry.is_(False))))
    assert run is not None
    assert record is not None
    assert (run.outcome, record.restart_run_id, live) == (RunOutcome.STOPPED, None, [])
    assert record.note is not None
    assert "dry run" in record.note
    [point] = (await client.get(f"{URL}/tasks/{keys[0]}/points")).json()
    assert (point["runs"], lost.run_id in [each["id"] for each in point["run_list"]]) == (2, False)


async def test_a_dry_run_is_never_started_again_as_a_live_one(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await hold_issues(app)
    await add_tasks(client, 1)
    await make_current(app, client, "cfg-1")
    [dry] = benchmark_runs(temporal)
    await end_run(client, dry, "cfg-1")
    started = list(temporal.started)

    # as `fact dev` restarts the runs a breaking upgrade stopped (`fact.cli.restarts`)
    body = {"task_key": dry.task.key, "project": PROJECT, "override_deps": True, "restart_of": dry.run_id}
    refused = await client.post("/api/v1/runs", json=body)

    assert refused.status_code == HTTPStatus.CONFLICT
    assert "dry run" in refused.text
    assert temporal.started == started


async def test_a_dry_run_terminated_in_temporal_leaves_its_task_unheld(
    app: FastAPI, client: AsyncClient, temporal: FakeTemporal
) -> None:
    await hold_issues(app)
    keys = await add_tasks(client, 1)
    await make_current(app, client, "cfg-1")
    [dry] = benchmark_runs(temporal)
    async with app.state.sessions() as session:
        run = await session.get(Run, dry.run_id)
        assert run is not None
        run.created_at = run.started_at = datetime.now(UTC) - timedelta(minutes=30)
        workflow_id = run.workflow_id
        await session.commit()
    temporal.closed[workflow_id] = Closed(WorkflowExecutionStatus.TERMINATED, datetime.now(UTC))

    assert await record_closed_runs(app.state, PROJECT) == [workflow_id]

    async with app.state.sessions() as session:
        task = await store.find(session, keys[0])
    assert task is not None
    assert "fact:needs-human" not in task.labels  # no restart would release it
