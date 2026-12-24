"""Which runs wait for a scorer (`fact.api.scorer_waits`): each ask has a run scored once, whatever the version."""

from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fact.api.scorer_waits import waiting_runs
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.models import Project, Run
from fact.core.score_models import RunScore
from fact.core.scorers import ScorerRow
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from scheduler_env import write_config
from scoring_env import FIRST, TASK, VERSION, ended_runs
from sqlalchemy import select
from task_repo import PROJECT


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, checkout, pool_cap=3)))
    reset_settings()
    yield Settings()
    reset_settings()


async def test_sample_takes_every_run_or_none_and_never_a_scoring_nor_a_built_in_run(app: FastAPI) -> None:
    runs = await ended_runs(app, 4)
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        scoring = Run(id="scoring", workflow_id="wf-s", project_id=project.id, task_key=TASK, workflow_type="scorer")
        scoring.status, scoring.trigger, scoring.dry = RunStatus.FINISHED, RunTrigger.SCORE, True
        scoring.started_at, scoring.ended_at, scoring.holds_slot = FIRST, FIRST + timedelta(hours=1), False
        edit = Run(
            id="edit", workflow_id="wf-e", project_id=project.id, task_key="fact:acme/edit-1", workflow_type="edit"
        )
        edit.status, edit.outcome, edit.built_in = RunStatus.FINISHED, RunOutcome.SUCCEEDED, True  # an AI edit's
        edit.started_at, edit.ended_at, edit.holds_slot = FIRST, FIRST + timedelta(hours=1), False
        session.add_all([scoring, edit])
        await session.commit()
        base = {"project_id": project.id, "task_key": TASK, "version": VERSION}
        created = FIRST - timedelta(days=1)
        every = ScorerRow(name="every", sample=1.0, batch=100, created_at=created, ranges=[], **base)
        none = ScorerRow(name="none", sample=0.0, batch=100, created_at=created, ranges=[], **base)
        past = [{"start": created.isoformat(), "end": (FIRST + timedelta(days=1)).isoformat()}]
        past[0] |= {"asked_at": FIRST.isoformat(), "version": VERSION}  # Score past runs
        ranged = ScorerRow(name="ranged", sample=0.0, batch=100, created_at=created, ranges=past, **base)
        assert await waiting_runs(session, every) == runs
        assert await waiting_runs(session, none) == []
        assert await waiting_runs(session, ranged) == runs  # asked for, a built-in run still never waits


async def test_a_new_version_scores_nothing_again_until_score_past_runs_asks_for_it(app: FastAPI) -> None:
    benched, sampled, ranged = await ended_runs(app, 3)
    async with app.state.sessions() as session:
        project = await session.scalar(select(Project).where(Project.name == PROJECT))
        assert project is not None
        point = BenchmarkPoint(project_id=project.id, task_key=TASK, config_version=VERSION, fact_version="f")
        session.add(point)
        await session.flush()
        session.add(BenchmarkRun(run_id=benched, point_id=point.id, scorers=["bench"]))
        base = {"project_id": project.id, "batch": 100, "task_key": TASK, "version": VERSION}
        asked_at = FIRST + timedelta(hours=1)
        window = {"start": FIRST.isoformat(), "end": asked_at.isoformat(), "version": VERSION}
        scorers = {
            benched: ScorerRow(name="bench", sample=0.0, created_at=asked_at, ranges=[], **base),
            sampled: ScorerRow(name="every", sample=1.0, created_at=FIRST, ranges=[], **base),
            ranged: ScorerRow(
                name="past", sample=0.0, created_at=FIRST, ranges=[{**window, "asked_at": asked_at.isoformat()}], **base
            ),
        }
        session.add_all(scorers.values())
        for run_id, scorer in scorers.items():
            assert run_id in await waiting_runs(session, scorer)
            session.add(_quality(run_id, scorer, VERSION, asked_at + timedelta(minutes=1)))
            await session.flush()
            scorer.version = "cfg-2"
            assert run_id not in await waiting_runs(session, scorer)

        past = scorers[ranged]
        again_at = asked_at + timedelta(minutes=2)
        past.ranges = [{**window, "version": "cfg-2", "asked_at": again_at.isoformat()}]
        assert ranged in await waiting_runs(session, past)  # an older version scored it, before the ask
        session.add(_quality(ranged, past, "cfg-2", again_at + timedelta(minutes=1)))
        await session.flush()
        past.version = "cfg-3"
        assert ranged not in await waiting_runs(session, past)


def _quality(run_id: str, scorer: ScorerRow, version: str, at: datetime) -> RunScore:
    return RunScore(run_id=run_id, name="quality", value=1, scorer=scorer.name, scorer_version=version, recorded_at=at)
