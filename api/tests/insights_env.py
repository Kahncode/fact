"""Shared by the Insights tests: their clock, the period they ask for and the runs and steps they seed."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fact.core.models import Run, Step

DAY1 = datetime(2026, 1, 1, 9, tzinfo=UTC)
WEEK = {"days": 7}  # with `today`: 28 December to 3 January, day 3
SINCE, UNTIL = "2025-12-28T00:00:00Z", "2026-01-04T00:00:00Z"  # the same, as the Runs list filters it


def set_now(monkeypatch: pytest.MonkeyPatch, now: datetime) -> None:
    monkeypatch.setattr("fact.api.routers.insights.utcnow", lambda: now)


@pytest.fixture(autouse=True)
def today(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make it 4 January, for the Insights routes."""
    set_now(monkeypatch, DAY1 + timedelta(days=3))


def _step(run: str, stage: str, seconds: float, cost: str | None = None, **fields: Any) -> Step:  # noqa: ANN401
    start = DAY1 + timedelta(hours=fields.pop("hour", 0))
    values = {"executor": "agent", "status": "finished", "outcome": "passed", "harness": "claude" if cost else None}
    values |= {"started_at": start, "ended_at": start + timedelta(seconds=seconds)} | fields
    return Step(run_id=run, stage_id=stage, cost_usd=Decimal(cost) if cost else None, **values)


def _run(name: str, day: int, cost: str = "0", **fields: Any) -> Run:  # noqa: ANN401
    values = {"workflow_type": "task", "status": "finished", "task_key": f"task:{name}"} | fields
    created = DAY1 + timedelta(days=day - 1)
    return Run(id=name, workflow_id=name, created_at=created, cost_usd=Decimal(cost), **values)
