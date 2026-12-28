"""Cost per day and human actions per day on the Insights endpoints (`fact.api.insight_days`)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fact.core.models import Notification, Project, Run, Step
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

DAY1 = datetime(2026, 1, 1, tzinfo=UTC)
WINDOW = {"from": "2026-01-01T00:00:00Z", "to": "2026-01-04T00:00:00Z"}


def _at(day: int, hour: int = 12) -> datetime:
    return DAY1 + timedelta(days=day - 1, hours=hour)


def _step(
    stage: str,
    ended: datetime,
    cost: str | None,
    harness: str | None = "claude",
    **fields: Any,  # noqa: ANN401
) -> Step:
    usd = Decimal(cost) if cost is not None else None
    values = {"executor": "agent", "status": "finished", "started_at": ended - timedelta(minutes=5)} | fields
    return Step(run_id="r1", stage_id=stage, ended_at=ended, cost_usd=usd, harness=harness, **values)


async def _project(session: Any) -> int:  # noqa: ANN401
    return (await session.scalar(select(Project.id).where(Project.name == "fact"))) or 0


async def test_cost_counts_known_cost_on_the_day_each_step_ended_and_unknown_apart(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        # created before the window: its steps count on the days they ended
        project = await _project(session)
        session.add(
            Run(
                id="r1",
                workflow_id="r1",
                workflow_type="task",
                task_key="task:r1",
                project_id=project,
                created_at=_at(0),
            )
        )
        await session.flush()
        session.add_all(
            [
                _step("implement", _at(1, 1), "1.25"),
                _step("implement", _at(1, 23), "0.75", attempt=2),
                _step("review", _at(3), None),  # ran an agent, reported no cost: unknown, never 0
                _step("checks", _at(2), None, harness=None, executor="shell"),  # no model: no cost to know
                # a script's calls: a cost known, then one unknown
                _step("judge", _at(2), "0.0004", harness=None, executor="shell", served_model="acme/judge"),
                _step("judge", _at(2), None, harness=None, executor="shell", served_model="acme/judge", attempt=2),
                _step("plan", _at(2), "5", status="running"),  # not finished yet
                _step("fix", _at(4), "9"),  # after the window
            ]
        )
        await session.commit()

    body = (await client.get("/api/v1/projects/fact/insights", params=WINDOW)).json()

    days = [(d["day"], Decimal(d["cost_usd"]), d["cost_unknown_steps"], d["runs"]) for d in body["cost_days"]]
    assert days == [  # two steps of one run count it once; a day of only an unknown cost counts its run
        ("2026-01-01", Decimal(2), 0, 1),
        ("2026-01-02", Decimal("0.0004"), 1, 1),
        ("2026-01-03", Decimal(0), 1, 1),
    ]
    whole = {**WINDOW, "from": "2025-12-31T00:00:00Z"}  # the run's own numbers: a window it was created in
    body = (await client.get("/api/v1/projects/fact/insights", params=whole)).json()
    judge = next(s for s in body["stages"] if s["stage_id"] == "judge")
    (model,) = [m for m in body["models"] if m["model"] == "acme/judge"]
    for counted in (judge, model):
        assert (Decimal(counted["cost_usd"]), counted["cost_unknown_steps"]) == (Decimal("0.0004"), 1)
    # a day opens as many runs as it counts, created before the window
    for day, *_, runs in days:
        start = datetime.fromisoformat(day).replace(tzinfo=UTC)
        params = {"cost_since": start.isoformat(), "cost_until": (start + timedelta(days=1)).isoformat()}
        response = await client.get("/api/v1/projects/fact/runs", params=params)
        assert int(response.headers["X-Total-Count"]) == runs, day


def _notice(
    key: str, notification_type: str, created: datetime, resolved: datetime | None, project: int | None
) -> Notification:
    return Notification(
        notification_type=notification_type,
        title=key,
        dedupe_key=key,
        created_at=created,
        resolved_at=resolved,
        project_id=project,
    )


async def test_human_actions_count_opened_resolved_and_the_backlog_at_each_days_end(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        project = await _project(session)
        session.add_all(
            [
                _notice("before", "gate_waiting", _at(0), _at(2), project),  # open on entering the window
                _notice("same-day", "prs_ready", _at(1, 9), _at(1, 10), project),
                _notice("held", "task_held", _at(1), None, project),  # never resolved
                _notice("held-later", "task_held", _at(2), _at(3), project),
                _notice("error", "error", _at(3), None, None),  # about no project: in no project's count
                _notice("config_unreadable:fact", "error", _at(1), None, project),  # a problem: its banner says it
                _notice("informs", "run_finished", _at(1), None, project),  # asks nothing
                _notice("failed", "run_failed", _at(1), None, project),  # informs: the scheduler retries it
                _notice("gone", "gate_waiting", _at(0), _at(0, 13), project),  # resolved before the window
            ]
        )
        await session.commit()

    fact = (await client.get("/api/v1/projects/fact/insights", params=WINDOW)).json()

    def days(body: dict[str, Any]) -> list[tuple[str, int, int, int]]:
        return [(d["day"], d["opened"], d["resolved"], d["outstanding"]) for d in body["action_days"]]

    assert days(fact) == [("2026-01-01", 2, 1, 2), ("2026-01-02", 1, 1, 2), ("2026-01-03", 0, 1, 1)]
