"""
A scorer's page (`fact.api.scorer_scores`): one of its scores per week over 90 days, and the runs it scored.

The world is planning's (`planning_env`). Now is Saturday 2026-12-26, so the weeks go from Monday September 21, which
holds the 90th day back (the 27th), to December 21.
"""

from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

import pytest
from experiments_env import experiment_settings, project_id
from fact.api.scorer_tasks import keep_scorers
from fact.core import clock
from fact.core.enums import RunOutcome, RunStatus
from fact.core.models import Project, Run, RunScore
from fact.core.scorers import ScorerSpec
from fact.core.settings import Settings, reset_settings
from fastapi import FastAPI
from httpx import AsyncClient
from planning_env import FakeTemporal, planning_app
from task_repo import PROJECT

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
SCORER = f"/api/v1/projects/{PROJECT}/scorers/judge"


@pytest.fixture
def settings(tmp_path: Path, checkout: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    yield experiment_settings(tmp_path, checkout, monkeypatch)
    reset_settings()


@pytest.fixture
async def app(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FastAPI]:
    async with planning_app(settings, FakeTemporal()) as application:
        async with application.state.sessions() as session:
            project = await session.get(Project, await project_id(application))
            assert project is not None
            await keep_scorers(session, project, [ScorerSpec(name="judge")], "cfg-2")
        monkeypatch.setattr(clock, "now", lambda: NOW)
        yield application


def _score(run_id: str, value: float, *, minute: int = 0, **fields: str) -> RunScore:
    written = {"name": "quality", "scorer": "judge", "scorer_version": "cfg-1", **fields}
    return RunScore(run_id=run_id, value=value, recorded_at=NOW - timedelta(minutes=60 - minute), **written)


async def _record(app: FastAPI, ended: dict[str, datetime], scores: list[RunScore]) -> None:
    """Write acme's runs, each ended when `ended` says (dry: one named `dry-...`), and their scores."""
    project = await project_id(app)
    async with app.state.sessions() as session:
        for run_id, at in ended.items():
            session.add(
                Run(
                    id=run_id,
                    workflow_id=f"wf-{run_id}",
                    project_id=project,
                    task_key="gh:acme/app#4",
                    workflow_type="standard",
                    status=RunStatus.FINISHED,
                    outcome=RunOutcome.SUCCEEDED,
                    ended_at=at,
                    dry=run_id.startswith("dry"),
                    holds_slot=False,
                )
            )
        await session.flush()
        session.add_all(scores)
        await session.commit()


async def test_each_week_has_the_median_and_spread_of_its_live_runs_latest_values(
    app: FastAPI, client: AsyncClient
) -> None:
    sunday, monday = datetime(2026, 12, 20, 23, 59, tzinfo=UTC), datetime(2026, 12, 21, tzinfo=UTC)
    ended = {
        "even-1": sunday,
        "even-2": sunday,
        "odd-1": monday,
        "odd-2": monday,
        "odd-3": monday,
        "dry-1": monday,
        "first": NOW - timedelta(days=90),
        "too-old": NOW - timedelta(days=90, seconds=1),
    }
    values = {"even-1": 0.2, "even-2": 0.6, "odd-1": 0.9, "odd-2": 0.5, "odd-3": 0.1, "dry-1": 0, "first": 1}
    scores = [_score(run_id, value) for run_id, value in {**values, "too-old": 0}.items()]
    again = _score("odd-3", 0.8, minute=5, scorer_version="cfg-2")
    others = [_score("odd-1", 7, minute=9, name="scope"), _score("odd-1", 7, minute=9, scorer="lines")]
    await _record(app, ended, [*scores, again, *others])

    weeks = (await client.get(f"{SCORER}/weeks", params={"score": "quality"})).json()

    assert [weeks[0]["week"], weeks[-1]["week"], len(weeks)] == ["2026-09-21", "2026-12-21", 14]
    assert {each["week"]: each["spread"] for each in weeks if each["spread"]} == {
        "2026-09-21": {"median": 1, "low": 1, "high": 1, "count": 1},
        "2026-12-14": {"median": pytest.approx(0.4), "low": 0.2, "high": 0.6, "count": 2},
        "2026-12-21": {"median": 0.8, "low": 0.5, "high": 0.9, "count": 3},
    }


async def test_the_scored_runs_come_a_page_at_a_time_in_the_order_asked_each_once(
    app: FastAPI, client: AsyncClient
) -> None:
    scores = [
        _score("a", 0.1, minute=1),
        _score("b", 0.5, minute=2, note="One helper repeated."),
        _score("dry-c", 0.7, minute=3),
        _score("a", 0.9, minute=4, scorer_version="cfg-2"),
    ]
    await _record(app, dict.fromkeys(("a", "b", "dry-c"), NOW), scores)

    async def listed(order: str, **page: int) -> list[tuple[str, float]]:
        params: dict[str, str | int] = {"score": "quality", "order": order, **page}
        found = (await client.get(f"{SCORER}/runs", params=params)).json()
        assert found["total"] == 3  # noqa: PLR2004 - the runs scored, whatever the page
        return [(run["run_id"], run["value"]) for run in found["runs"]]

    assert await listed("latest") == [("a", 0.9), ("dry-c", 0.7), ("b", 0.5)]
    assert await listed("lowest") == [("b", 0.5), ("dry-c", 0.7), ("a", 0.9)]
    assert await listed("highest", limit=2) == [("a", 0.9), ("dry-c", 0.7)]
    assert await listed("highest", limit=2, offset=2) == [("b", 0.5)]
    [worst] = (await client.get(f"{SCORER}/runs", params={"score": "quality", "order": "lowest", "limit": 1})).json()[
        "runs"
    ]
    assert (worst["task_key"], worst["note"]) == ("gh:acme/app#4", "One helper repeated.")


@pytest.mark.parametrize("path", ["", "/weeks?score=quality", "/runs?score=quality"])
async def test_a_scorer_the_project_does_not_have_is_404(client: AsyncClient, path: str) -> None:
    answer = await client.get(f"/api/v1/projects/{PROJECT}/scorers/nobody{path}")

    assert answer.status_code == HTTPStatus.NOT_FOUND
