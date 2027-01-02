"""Which runs wait for a scorer (`fact.api.scorer_waits`): each ask has a run scored once, whatever the version."""

from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fact.api import scorer_waits
from fact.api.scorer_waits import advance_sample, waiting_runs
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun
from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.models import Project, Run
from fact.core.score_models import RunScore
from fact.core.scorers import ScorerRow, sampled
from fact.core.settings import CONFIG_VAR, Settings, reset_settings
from fastapi import FastAPI
from scheduler_env import write_config
from scoring_env import FIRST, TASK, VERSION, ended_runs
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from task_repo import PROJECT


@pytest.fixture
def settings(tmp_path: Path, acme_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    monkeypatch.setenv(CONFIG_VAR, str(write_config(tmp_path, acme_home, pool_cap=3)))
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
            id="chat",
            workflow_id="wf-e",
            project_id=project.id,
            task_key="fact:acme/gate-r1.ask-1",
            workflow_type="gate_chat",
        )
        edit.status, edit.outcome, edit.built_in = RunStatus.FINISHED, RunOutcome.SUCCEEDED, True  # a gate's chat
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


HALF = 0.5


async def _half(app: FastAPI, session: AsyncSession) -> tuple[ScorerRow, list[Run], list[Run]]:
    """Return a scorer of half the runs, and the ended runs its sample takes and leaves out, a minute apart."""
    ids = await ended_runs(app, 40)
    project = await session.scalar(select(Project).where(Project.name == PROJECT))
    assert project is not None
    scorer = ScorerRow(project_id=project.id, name="half", task_key=TASK, version=VERSION, sample=HALF, batch=100)
    scorer.created_at = FIRST
    session.add(scorer)
    await session.commit()
    runs = list(await session.scalars(select(Run).where(Run.id.in_(ids)).order_by(Run.id)))
    taken = [run for run in runs if sampled("half", run.id, HALF)]
    return scorer, taken, [run for run in runs if run not in taken]


async def _order(session: AsyncSession, scorer: ScorerRow, runs: list[Run]) -> None:
    """Make `runs` end a minute apart in this order, and every other run before the scorer was created."""
    for run in await session.scalars(select(Run).where(Run.project_id == scorer.project_id)):
        run.ended_at = FIRST - timedelta(days=1)
    for n, run in enumerate(runs):
        run.ended_at = FIRST + timedelta(minutes=n)
    await session.commit()


async def test_a_sample_moves_past_what_no_longer_waits_and_never_past_a_sampled_run_that_does(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scorer_waits, "SCAN", 2)
    async with app.state.sessions() as session:
        scorer, (scored, waiting, newer, *_), left = await _half(app, session)
        await _order(session, scorer, [*left[:3], scored, waiting, *left[3:6], newer])
        session.add(_quality(scored.id, scorer, VERSION, FIRST + timedelta(hours=1)))
        await session.commit()
        for _ in range(6):
            await advance_sample(session, scorer)
        assert await waiting_runs(session, scorer) == [waiting.id]
        session.add(_quality(waiting.id, scorer, VERSION, FIRST + timedelta(hours=1)))
        await session.commit()
        for _ in range(3):
            await advance_sample(session, scorer)
        assert await waiting_runs(session, scorer) == [newer.id]


async def test_a_changed_rate_applies_to_every_run_since_the_scorer_was_created(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        scorer, _, left = await _half(app, session)
        await _order(session, scorer, left)
        await advance_sample(session, scorer)
        assert scorer.sample_read_run_id == left[-1].id
        scorer.sample = 1.0
        await session.commit()
        assert await waiting_runs(session, scorer) == [run.id for run in left]
        await advance_sample(session, scorer)
        assert await waiting_runs(session, scorer) == [run.id for run in left]


async def test_a_run_whose_end_is_recorded_late_is_scored_even_at_or_before_the_time_passed(app: FastAPI) -> None:
    async with app.state.sessions() as session:
        scorer, taken, left = await _half(app, session)
        await _order(session, scorer, left)
        last = left[-1].ended_at
        assert last is not None
        same_time, earlier = taken[0], taken[1]
        for run in (same_time, earlier):
            run.status, run.ended_at = RunStatus.RUNNING, None
        await session.commit()
        await advance_sample(session, scorer)
        assert scorer.sample_read_run_id == left[-1].id
        assert await waiting_runs(session, scorer) == []

        same_time.status, same_time.ended_at = RunStatus.FINISHED, last
        earlier.status, earlier.ended_at = RunStatus.FINISHED, last - timedelta(minutes=5)
        await session.commit()
        for _ in range(2):  # kept from one call to the next until scored
            await advance_sample(session, scorer)
            assert await waiting_runs(session, scorer) == [earlier.id, same_time.id]
        session.add_all(_quality(run.id, scorer, VERSION, last) for run in (same_time, earlier))
        await session.commit()
        await advance_sample(session, scorer)
        assert (await waiting_runs(session, scorer), scorer.sample_read_open) == ([], [])
