"""The experiments' tests' world: planning's (`planning_env`), where `always` also lists the scorer `judge`."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fact.core.enums import RunOutcome, RunStatus
from fact.core.exposures import RunExposure
from fact.core.models import Project, Run
from fact.core.settings import Settings
from fastapi import FastAPI
from planning_env import planner_settings
from sqlalchemy import select
from task_repo import PROJECT

BASE = f"/api/v1/projects/{PROJECT}/experiments"
ENDED = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def experiment_settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    configured = planner_settings(tmp_path, acme_home, monkeypatch)
    yaml = acme_home / ".fact" / "project.yaml"
    described = "  always:\n    description: Try the on path.\n    scorers: [judge]\n"
    yaml.write_text(yaml.read_text(encoding="utf-8").replace("  always:\n", described, 1), encoding="utf-8")
    return configured


async def project_id(app: FastAPI, name: str = PROJECT) -> int:
    async with app.state.sessions() as session:
        found = await session.scalar(select(Project.id).where(Project.name == name))
        assert found is not None
        return found


async def exposed_runs(app: FastAPI) -> dict[str, str | None]:
    """Write acme's ended runs; return each one's arm of `always` (None: never exposed)."""
    arms = {"r-on-1": "on", "r-on-2": "on", "r-default": "default", "r-unexposed": None}
    project = await project_id(app)
    async with app.state.sessions() as session:
        for n, (run_id, arm) in enumerate(arms.items()):
            session.add(
                Run(
                    id=run_id,
                    workflow_id=f"wf-{run_id}",
                    project_id=project,
                    task_key="gh:acme/app#4",
                    workflow_type="standard",
                    status=RunStatus.FINISHED,
                    outcome=RunOutcome.SUCCEEDED,
                    complexity="standard",
                    started_at=ENDED + timedelta(minutes=n),
                    ended_at=ENDED + timedelta(minutes=n + 10),
                    holds_slot=False,
                )
            )
            await session.flush()
            if arm is not None:
                session.add(RunExposure(run_id=run_id, experiment="always", variant=arm, stage="implement"))
        await session.commit()
    return arms
