"""
A run's product events at the API's places (`fact.api.analytics_runs`): its end, and its change set merged.

The person is who started the run; the scheduler's runs have none (`test_closed_runs.py` sends those from the sync).
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus

from analytics_stub import StubPostHog
from fact.api.analytics import AnalyticsEvent
from fact.core.access_models import User
from fact.core.models import Run, Step
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import update

RUN = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "standard"}
PRS = [{"repo": "o/r", "number": 3, "url": "https://github.com/o/r/pull/3", "head_sha": "abc"}]


async def _run_by_a_person(app: FastAPI, client: AsyncClient) -> tuple[str, int, int]:
    """Record a run that a person started an hour ago, with two steps (one tried twice) and a known cost."""
    run = (await client.post("/api/v1/run-records", json=RUN)).json()
    async with app.state.sessions() as session, session.begin():
        user = User(supabase_id="ada", created_at=datetime.now(UTC))
        session.add(user)
        await session.flush()
        started = datetime.now(UTC) - timedelta(hours=1)
        values = {
            "started_by_user": user.id,
            "started_at": started,
            "cost_usd": Decimal("2.5"),
            "machine_seconds": 61.4,
        }
        await session.execute(update(Run).where(Run.id == run["id"]).values(**values))
        for attempt in (1, 2):
            session.add(Step(run_id=run["id"], stage_id="implement", executor="agent", attempt=attempt))
        return run["id"], user.id, run["project_id"]


async def test_a_run_ending_sends_run_ended_once_for_the_person_who_started_it(
    app: FastAPI, client: AsyncClient, posthog: StubPostHog
) -> None:
    run_id, user_id, project_id = await _run_by_a_person(app, client)
    await client.patch(f"/api/v1/runs/{run_id}", json={"status": "running"})
    assert posthog.of(AnalyticsEvent.RUN_ENDED) == []  # not ended yet

    ended = await client.patch(f"/api/v1/runs/{run_id}", json={"status": "finished", "outcome": "failed"})
    await client.patch(f"/api/v1/runs/{run_id}", json={"status": "finished", "outcome": "failed"})  # recorded again

    assert ended.status_code == HTTPStatus.OK, ended.text
    sent = posthog.one(AnalyticsEvent.RUN_ENDED)
    assert (sent.person, sent.groups) == (str(user_id), {"project": str(project_id)})
    wall = sent.properties.pop("wall_seconds")
    assert 3600 <= wall < 3700  # noqa: PLR2004 - started an hour ago
    assert sent.properties == {
        "run_id": run_id,
        "outcome": "failed",
        "workflow": "standard",
        "trigger": "manual",
        "machine_seconds": 61,
        "cost_bucket": "1_to_5",
        "steps": 2,
        "attempts": 2,
        "merge_review": None,
    }


async def test_a_change_set_recorded_merged_sends_change_set_merged_once(
    app: FastAPI, client: AsyncClient, posthog: StubPostHog
) -> None:
    run_id, user_id, project_id = await _run_by_a_person(app, client)
    url = f"/api/v1/runs/{run_id}/outputs/change_set"
    body = {"output_type": "change_set", "state": "open", "data": {"prs": PRS}}
    await client.put(url, json=body)
    assert posthog.of(AnalyticsEvent.CHANGE_SET_MERGED) == []

    merged = {**body, "state": "merged", "data": {"prs": PRS, "merge_review": "human_review"}}
    assert (await client.put(url, json=merged)).status_code == HTTPStatus.OK
    await client.put(url, json=merged)  # recorded again

    sent = posthog.one(AnalyticsEvent.CHANGE_SET_MERGED)
    assert (sent.person, sent.groups) == (str(user_id), {"project": str(project_id)})
    seconds = sent.properties.pop("seconds_from_run_start")
    assert 3600 <= seconds < 3700  # noqa: PLR2004
    assert sent.properties == {"run_id": run_id, "workflow": "standard", "merge_review": "human_review"}
