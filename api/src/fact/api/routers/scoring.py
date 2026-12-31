"""
Scorers' routes (`docs/spec/experiments.md`, Scorers; `fact.core.scorers`).

- `POST /api/v1/projects/{project}/scorers/{name}/score` (**Score past runs**, `project(write)`, audited
  `scorer.score`): stores a date range with the scorer's version, so the scorer scores once the runs that ended in
  it and that this version has not scored; then the project's pool is filled, which starts a scoring run when
  its turn comes (`fact.api.scoring_starts`). Answers how many runs wait for the scorer now (at most `WAITING_SHOWN`).
- `GET /api/v1/projects/{project}/scorers` (`project(read)`, anyone on a public project): the project's scorers still defined, by name, each with
  its scores, what it runs as, what asks for it, the runs it scored and its cost (`fact.api.scorer_list`), for Improve's
  Scorers view; `GET .../scorers/{name}` one of them. For its page (`fact.api.scorer_scores`), in the same policy:
  `GET .../scorers/{name}/weeks?score=` one of its scores per week over 90 days, live runs alone, and
  `GET .../scorers/{name}/runs?score=&order=` the runs it scored, a page. Each is 404 for a scorer the project has not.
- `GET /api/v1/runner/runs/{run_id}/score-targets` (`runner(run=True)`): what a scoring run scores, each of its scored
  runs' facts (`fact.api.score_targets`), or those of `scored` alone, for its `read_score_targets` activity, with its
  own run token.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Self

from fact.api import audit
from fact.api.auth import RUNNER, USER
from fact.api.auth import chat_words as words
from fact.api.auth.chat_acts import ChatLevel, chat_act
from fact.api.auth.policy import project as project_policy
from fact.api.auth.policy import runner
from fact.api.auth.resolvers import by_project
from fact.api.auth.scope import require_run_pool
from fact.api.deps import get_session
from fact.api.lookups import project_or_404, run_or_404
from fact.api.scheduler import start_ready
from fact.api.score_targets import score_targets
from fact.api.scorer_list import ScorerOut, project_scorers, scorer_out
from fact.api.scorer_scores import (
    MAX_RUNS_PAGE,
    RUNS_PAGE,
    ScoredOrder,
    ScoredRunPage,
    ScoreWeek,
    score_weeks,
    scored_runs,
)
from fact.api.scorer_waits import waiting_runs
from fact.core.model_columns import as_utc, utcnow
from fact.core.models import Project
from fact.core.scorers import ScorerRow, ScoreTarget
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
READ = [USER, project_policy("read", by_project(), anonymous=True)]
WAITING_SHOWN = 1000
MAX_RANGES = 50  # stored per scorer; the oldest go first


class ScoreRange(BaseModel):
    """The runs that ended from `start` to `end` (UTC when naive), both included."""

    start: datetime
    end: datetime

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end < self.start:
            msg = "end is before start"
            raise ValueError(msg)
        return self


class ScoreStarted(BaseModel):
    scorer: str
    version: str
    waiting: int  # the runs waiting for the scorer now, at most `WAITING_SHOWN`


async def _found(session: AsyncSession, project: str, name: str) -> tuple[Project, ScorerRow]:
    """Return the project's scorer still defined; 404 for none."""
    owner = await project_or_404(session, project)
    query = select(ScorerRow).where(
        ScorerRow.project_id == owner.id, ScorerRow.name == name, ScorerRow.deleted_at.is_(None)
    )
    scorer = await session.scalar(query)
    if scorer is None:
        raise HTTPException(HTTPStatus.NOT_FOUND, f"Project {project} has no scorer {name}")
    return owner, scorer


@router.get("/projects/{project}/scorers", dependencies=READ)
async def list_scorers(project: str, request: Request, session: Session) -> list[ScorerOut]:
    """List the project's scorers still defined, by name."""
    row = await project_or_404(session, project)
    return await project_scorers(request.app.state.settings, session, row)


@router.get("/projects/{project}/scorers/{name}", dependencies=READ)
async def read_scorer(project: str, name: str, request: Request, session: Session) -> ScorerOut:
    """Return one of the project's scorers, with what the list gives for it."""
    owner, scorer = await _found(session, project, name)
    return await scorer_out(request.app.state.settings, session, owner, scorer)


@router.get("/projects/{project}/scorers/{name}/weeks", dependencies=READ)
async def read_score_weeks(project: str, name: str, score: str, session: Session) -> list[ScoreWeek]:
    """Return each week of the last 90 days, oldest first, with its live runs' median, lowest and highest `score`."""
    _, scorer = await _found(session, project, name)
    return await score_weeks(session, scorer, score)


@router.get("/projects/{project}/scorers/{name}/runs", dependencies=READ)
async def list_scored_runs(  # noqa: PLR0913, PLR0917 - the route's parameters
    project: str,
    name: str,
    score: str,
    session: Session,
    order: ScoredOrder = ScoredOrder.LATEST,
    limit: Annotated[int, Query(ge=1, le=MAX_RUNS_PAGE)] = RUNS_PAGE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ScoredRunPage:
    """Return the runs that have the scorer's `score`, each once by its latest value: a page of `limit` after `offset`."""
    _, scorer = await _found(session, project, name)
    return await scored_runs(session, scorer, score, order, limit=limit, offset=offset)


@router.post(
    "/projects/{project}/scorers/{name}/score",
    dependencies=[
        USER,
        project_policy("write", by_project()),
        chat_act(
            ChatLevel.CONSEQUENCES,
            words.says("Score the past runs of {}", "Scored the past runs of {}", words.SPENDS),
            starts_run=True,
        ),
    ],
)
async def score_past_runs(  # noqa: PLR0913, PLR0917 - the route's parameters
    project: str, name: str, body: ScoreRange, request: Request, session: Session, background: BackgroundTasks
) -> ScoreStarted:
    """Have the scorer score the runs that ended in the range and its version has not scored; 404 for no such scorer."""
    row, scorer = await _found(session, project, name)
    window = {"start": as_utc(body.start).isoformat(), "end": as_utc(body.end).isoformat()}
    # the same range asked again takes the place of the first
    others = [r for r in scorer.ranges or [] if (r.get("start"), r.get("end")) != (window["start"], window["end"])]
    asked = {**window, "asked_at": utcnow().isoformat(), "version": scorer.version}
    scorer.ranges = [*others, asked][-MAX_RANGES:]
    await audit.record(session, request, "scorer.score", name, project=row)
    await session.commit()
    waiting = len(await waiting_runs(session, scorer, limit=WAITING_SHOWN))
    background.add_task(start_ready, request.app.state, row.name)
    return ScoreStarted(scorer=name, version=scorer.version, waiting=waiting)


@router.get("/runner/runs/{run_id}/score-targets", dependencies=[RUNNER, runner(run=True)])
async def read_score_targets(
    run_id: str, request: Request, session: Session, scored: str | None = None
) -> list[ScoreTarget]:
    """
    Return the facts of each run the scoring run scores (`runs.scores_runs`), in its order; [] for another run.

    With `scored`, of that one alone; [] when the scoring run does not score it.
    """
    run = await run_or_404(session, run_id)
    await require_run_pool(request, session, run)
    runs = [each for each in run.scores_runs or [] if scored is None or each == scored]
    return await score_targets(request.app.state.settings, session, runs)
