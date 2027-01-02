"""Each project's activity: its runs going, its change sets merged per day over the last 7 days, failures and cost."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Any

from fact.core.models import Project, Run, RunOutputRow
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select


def _run(name: str, created: datetime, project_id: int, **fields: Any) -> Run:  # noqa: ANN401
    values = {"workflow_type": "task", "status": "finished", "task_key": f"task:{name}"} | fields
    return Run(id=name, workflow_id=name, created_at=created, project_id=project_id, **values)


def _merged(run: str, at: datetime, prs: int) -> RunOutputRow:
    data = {"prs": [{"repo": f"example/repo-{n}", "number": n} for n in range(prs)]}
    return RunOutputRow(
        run_id=run, key="change_set", output_type="change_set", state="merged", data=data, updated_at=at
    )


async def test_activity_counts_each_project(app: FastAPI, client: AsyncClient) -> None:
    now = datetime.now(UTC)
    async with app.state.sessions() as session:
        fact = await session.scalar(select(Project.id).where(Project.name == "fact"))
        assert fact is not None
        session.add(Project(name="quiet", home_repo="example/quiet"))
        session.add_all(
            [
                _run("old", now - timedelta(days=30), fact, outcome="succeeded", cost_usd=Decimal(9)),
                _run("merged", now - timedelta(days=2), fact, outcome="succeeded", cost_usd=Decimal("1.5")),
                _run("failed", now, fact, outcome="failed", cost_usd=Decimal(1), cost_unknown_steps=1),
                _run("going", now, fact, status="running"),
            ]
        )
        await session.flush()
        session.add_all([_merged("old", now - timedelta(days=20), 1), _merged("merged", now - timedelta(days=2), 2)])
        await session.commit()

    response = await client.get("/api/v1/project-activity")

    assert response.status_code == HTTPStatus.OK, response.text
    by_name = {row["project"]: row for row in response.json()}
    found = by_name["fact"]
    assert [day["change_sets"] for day in found["merged_days"]] == [0, 0, 0, 0, 1, 0, 0]  # one, over two repositories
    assert found["merged_days"][-1]["day"] == now.date().isoformat()
    assert datetime.fromisoformat(found["last_merged_at"]).date() == (now - timedelta(days=2)).date()
    assert (found["running"], found["failed_runs"], found["cost_unknown_steps"]) == (1, 1, 1)
    assert Decimal(found["cost_usd"]) == Decimal("2.5")
    quiet = by_name["quiet"]
    assert (quiet["running"], quiet["last_merged_at"], sum(d["change_sets"] for d in quiet["merged_days"])) == (
        0,
        None,
        0,
    )
