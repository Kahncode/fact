"""Human actions per day on a project's Insights (`fact.api.insight_actions`)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fact.core.models import Notification, Project
from fastapi import FastAPI
from httpx import AsyncClient
from insights_env import WEEK, today  # noqa: F401 - the clock
from sqlalchemy import select

DAY1 = datetime(2026, 1, 1, tzinfo=UTC)


def _at(day: int, hour: int = 12) -> datetime:
    return DAY1 + timedelta(days=day - 1, hours=hour)


async def _project(session: Any) -> int:  # noqa: ANN401
    return (await session.scalar(select(Project.id).where(Project.name == "fact"))) or 0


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
                _notice("before", "gate_waiting", _at(0), _at(2), project),  # open on entering day 1
                _notice("same-day", "prs_ready", _at(1, 9), _at(1, 10), project),
                _notice("held", "task_held", _at(1), None, project),  # never resolved
                _notice("held-later", "task_held", _at(2), _at(3), project),
                _notice("error", "error", _at(3), None, None),  # about no project: in no project's count
                _notice("config_unreadable:fact", "error", _at(1), None, project),  # a problem: its banner says it
                _notice("informs", "step_notice", _at(1), None, project),  # asks nothing
                _notice("failed", "run_failed", _at(1), None, project),  # informs: the scheduler retries it
                _notice("gone", "gate_waiting", _at(0), _at(0, 13), project),  # resolved before day 1
            ]
        )
        await session.commit()

    fact = (await client.get("/api/v1/projects/fact/insights", params=WEEK)).json()

    def days(body: dict[str, Any]) -> list[tuple[str, int, int, int]]:
        return [(d["day"], d["opened"], d["resolved"], d["outstanding"]) for d in body["action_days"][-3:]]

    assert days(fact) == [("2026-01-01", 2, 1, 2), ("2026-01-02", 1, 1, 2), ("2026-01-03", 0, 1, 1)]
