"""`GET /projects/{project}/started-tasks`: the runs, not planning runs, that started a planning commit's tasks."""

from datetime import UTC, datetime, timedelta

from fact.core.enums import RunStatus, RunTrigger
from fact.core.models import Project, Run, RunOutputRow
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

T0 = datetime(2026, 12, 1, tzinfo=UTC)
EDITED, OTHER = "gh:Kahncode/fact#1", "gh:Kahncode/fact#2"


async def test_it_lists_the_runs_that_started_each_task_but_planning_runs(app: FastAPI, client: AsyncClient) -> None:
    async with app.state.sessions() as session, session.begin():
        own = await session.scalar(select(Project.id).where(Project.name == "fact"))
        factory = await session.scalar(select(Project.id).where(Project.name == "_factory"))

        def run(run_id: str, key: str, minutes: int, **extra: object) -> Run:
            fields = {"project_id": own, "task_key": key, "workflow_type": "standard", "status": RunStatus.FINISHED}
            created = T0 + timedelta(minutes=minutes)
            return Run(id=run_id, workflow_id=f"wf-{run_id}", created_at=created, **(fields | extra))

        session.add_all(
            [
                run("r-open", EDITED, 2, status=RunStatus.RUNNING),
                run("r-failed", EDITED, 1, outcome="error"),  # ended, whatever became of it: still started
                run("r-plan", EDITED, 0, trigger=RunTrigger.PLAN, status=RunStatus.WAITING),  # a planning run
                run("r-plan-only", OTHER, 0, trigger=RunTrigger.PLAN),
                run("r-built-in", OTHER, 3, built_in=True),  # a built-in run of this project: its own
                run("r-elsewhere", OTHER, 4, project_id=factory),  # another project's
                run("r-unasked", "gh:Kahncode/fact#3", 0),
            ]
        )
        await session.flush()
        session.add(RunOutputRow(run_id="r-failed", key="change_set", output_type="change_set", state="open", data={}))
        session.add(
            RunOutputRow(run_id="r-built-in", key="change_set", output_type="change_set", state="merged", data={})
        )

    response = await client.get("/api/v1/projects/fact/started-tasks", params=[("key", EDITED), ("key", OTHER)])

    assert response.status_code == 200  # noqa: PLR2004
    runs = [(r["task_key"], r["run_id"], r["open"]) for r in response.json()["runs"]]
    assert [r["run_id"] for r in response.json()["runs"] if r["in_review"]] == ["r-failed"]  # merged: no longer
    assert response.json()["runs"][0]["created_at"].startswith("2026-12-01T00:01")
    assert runs == [(EDITED, "r-failed", False), (EDITED, "r-open", True), (OTHER, "r-built-in", False)]
