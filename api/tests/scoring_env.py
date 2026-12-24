"""The scoring tests' runs and scorer: acme's `judge`, and ended runs of its #4, a minute apart."""

from datetime import UTC, datetime, timedelta

from fact.core.enums import RunOutcome, RunStatus
from fact.core.models import Project, Run
from fastapi import FastAPI
from sqlalchemy import select
from task_repo import PROJECT

SCORER = "judge"
TASK = f"fact:{PROJECT}/scorer-{SCORER}"
VERSION = "cfg-1"
FIRST = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


async def ended_runs(app: FastAPI, count: int) -> list[str]:
    """Record `count` ended runs of acme's #4, a minute apart (straight in the database: no run end fills the pool)."""
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        runs = [
            Run(
                id=f"run{n:03}",
                workflow_id=f"wf-{n}",
                project_id=project.id,
                task_key="gh:acme/app#4",
                workflow_type="standard",
                status=RunStatus.FINISHED,
                outcome=RunOutcome.SUCCEEDED,
                started_at=FIRST + timedelta(minutes=n - 5),
                ended_at=FIRST + timedelta(minutes=n),
                holds_slot=False,
            )
            for n in range(count)
        ]
        session.add_all(runs)
        await session.commit()
        return [run.id for run in runs]
