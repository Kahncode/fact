"""Change sets merged per day: each on its merge day, split by whether a person acted, as the Runs list filters."""

from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Any

from fact.core.models import Project, Run, RunOutputRow, Step
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

DAY1 = datetime(2026, 1, 1, 9, tzinfo=UTC)
WINDOW = {"from": "2026-01-01T00:00:00Z", "to": "2026-01-04T00:00:00Z"}


def _gate(run: str, stage: str, **fields: Any) -> Step:  # noqa: ANN401
    values = {"executor": "gate", "status": "finished", "outcome": "passed", "started_at": DAY1} | fields
    return Step(run_id=run, stage_id=stage, **values)


def _merged(run: str, day: int, repos: tuple[str, ...] = ("example/fact",)) -> RunOutputRow:
    merged_at = DAY1 + timedelta(days=day - 1, hours=5)
    data = {"prs": [{"repo": repo, "number": 1} for repo in repos]}
    return RunOutputRow(
        run_id=run, key="change_set", output_type="change_set", state="merged", data=data, updated_at=merged_at
    )


async def _totals(client: AsyncClient, start: str, end: str) -> tuple[int, int]:
    """Return the Runs list's totals of the runs merged in [start, end) with no one acting, and after a person acted."""
    found = []
    for merged_by in ("no_person", "person"):
        params = {"merged_since": start, "merged_until": end, "merged_by": merged_by}
        response = await client.get("/api/v1/projects/fact/runs", params=params)
        assert response.status_code == HTTPStatus.OK, response.text
        found.append(int(response.headers["X-Total-Count"]))
    return found[0], found[1]


async def test_change_sets_count_once_on_their_merge_day_by_whether_a_person_acted(
    app: FastAPI, client: AsyncClient
) -> None:
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project.id).where(Project.name == "fact"))
        # all created before the window: one merged in it after waiting for a review, one after the window, one after
        # a gate, and one with no one acting, across two repositories (two PRs, one change set)
        for name in ("early", "late", "gate", "auto"):
            created = DAY1 - timedelta(days=1)
            values = {"workflow_type": "task", "status": "finished", "outcome": "succeeded", "task_key": f"task:{name}"}
            session.add(Run(id=name, workflow_id=name, project_id=project, created_at=created, **values))
        await session.flush()
        session.add_all(
            [
                _gate("early", "wait_for_review", status="running", outcome=None),
                _merged("early", day=2),
                _merged("late", day=4),
                _gate("gate", "needs_human"),
                _merged("gate", day=1),
                _merged("auto", day=3, repos=("example/fact", "example/docs")),
            ]
        )
        await session.commit()

    body = (await client.get("/api/v1/projects/fact/insights", params=WINDOW)).json()
    merges = [(d["day"], d["no_person"], d["needed_person"]) for d in body["merged_days"]]

    assert merges == [("2026-01-01", 0, 1), ("2026-01-02", 0, 1), ("2026-01-03", 1, 0)]
    # a day's segment and a legend entry open as many runs as they count
    for day, no_person, needed_person in merges:
        start = datetime.fromisoformat(day).replace(tzinfo=UTC)
        assert await _totals(client, start.isoformat(), (start + timedelta(days=1)).isoformat()) == (
            no_person,
            needed_person,
        )
    assert await _totals(client, WINDOW["from"], WINDOW["to"]) == (1, 2)
