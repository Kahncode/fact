"""Shared by the Insights tests: the window they ask for and the runs and steps they seed."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fact.core.models import Run, Step

DAY1 = datetime(2026, 1, 1, 9, tzinfo=UTC)
WINDOW = {"from": "2026-01-01T00:00:00Z", "to": "2026-01-04T00:00:00Z"}


def _step(run: str, stage: str, seconds: float, cost: str | None = None, **fields: Any) -> Step:  # noqa: ANN401
    start = DAY1 + timedelta(hours=fields.pop("hour", 0))
    values = {"executor": "agent", "status": "finished", "outcome": "passed", "harness": "claude" if cost else None}
    values |= {"started_at": start, "ended_at": start + timedelta(seconds=seconds)} | fields
    return Step(run_id=run, stage_id=stage, cost_usd=Decimal(cost) if cost else None, **values)


def _run(name: str, day: int, cost: str = "0", **fields: Any) -> Run:  # noqa: ANN401
    values = {"workflow_type": "task", "status": "finished", "task_key": f"task:{name}"} | fields
    created = DAY1 + timedelta(days=day - 1)
    return Run(id=name, workflow_id=name, created_at=created, cost_usd=Decimal(cost), **values)
