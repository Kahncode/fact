"""
A run's scores: named numbers about it, written any time after it ended (`docs/spec/experiments.md`, Measures).

A scorer's scoring run writes them with its run token, which reaches any run of its own project (never another
project's), or the service does; a pool token never. One row per run, name, scorer and scorer version: writing the
same again replaces its value, note and scoring run.
"""

from typing import Annotated

from fact.api.auth import RUNNER, USER
from fact.api.auth.policy import project, runner
from fact.api.auth.resolvers import by_run
from fact.api.auth.scope import caller_run, refuse_pool_token, require_project_run
from fact.api.deps import get_session
from fact.api.events import ChangeType, changed
from fact.api.run_schemas import ScoreIn, ScoreOut
from fact.core.model_columns import utcnow
from fact.core.models import Run
from fact.core.score_models import RunScore
from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/v1")

Session = Annotated[AsyncSession, Depends(get_session)]
Scores = Annotated[list[ScoreIn], Body(max_length=200)]


@router.put("/runs/{run_id}/scores", dependencies=[RUNNER, runner(run=True), Depends(refuse_pool_token)])
async def record_scores(run_id: str, body: Scores, request: Request, session: Session) -> list[ScoreOut]:
    """
    Record scores about the run, each replacing the one of the same name, scorer and scorer version (idempotent).

    A run token records only about a run of its own project, and is the scoring run of what it writes. Returns every
    score of the run.
    """
    if (run := await session.get(Run, run_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    await require_project_run(request, session, run)
    writer, project_id = caller_run(request), run.project_id  # read now: a rollback in `_save` expires `run`
    for score in _last_of_each(body):
        written = score if writer is None else score.model_copy(update={"scoring_run_id": writer})
        await _save(session, run_id, project_id, written)
    return await _scores(session, run_id)


@router.get("/runs/{run_id}/scores", dependencies=[USER, project("read", by_run(), anonymous=True)])
async def list_scores(run_id: str, session: Session) -> list[ScoreOut]:
    """Read the run's scores, by name then scorer."""
    if await session.get(Run, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown run: {run_id}")
    return await _scores(session, run_id)


def _last_of_each(scores: list[ScoreIn]) -> list[ScoreIn]:
    """Keep the last of the scores a list names twice (same name, scorer and version), as writing them in turn would."""
    return list({(s.name, s.scorer, s.scorer_version): s for s in scores}.values())


async def _save(session: AsyncSession, run_id: str, project_id: int, score: ScoreIn) -> None:
    """
    Create the score or replace the one of the same name, scorer and scorer version, and commit.

    Hints the scored run: its page shows the score, and the run that wrote it is another one. No query runs between the
    `add` and the commit: it would flush the new row, and raise the race's `IntegrityError` outside the `try`.
    """
    row = await _score(session, run_id, score)
    if row is None:
        session.add(RunScore(run_id=run_id, **score.model_dump()))
        changed(session, ChangeType.RUN, [run_id], project_id)
        try:
            await session.commit()
        except IntegrityError:  # the same score written at the same moment: update the row that won
            await session.rollback()
            row = await _score(session, run_id, score)
            if row is None:
                raise
        else:
            return
    row.value, row.note, row.scoring_run_id = score.value, score.note, score.scoring_run_id
    row.recorded_at = utcnow()
    changed(session, ChangeType.RUN, [run_id], project_id)
    await session.commit()


async def _score(session: AsyncSession, run_id: str, score: ScoreIn) -> RunScore | None:
    """Find the run's score of that name, scorer and version; a missing scorer or version matches only a missing one."""
    query = select(RunScore).where(
        RunScore.run_id == run_id,
        RunScore.name == score.name,
        RunScore.scorer.is_(None) if score.scorer is None else RunScore.scorer == score.scorer,
        RunScore.scorer_version.is_(None)
        if score.scorer_version is None
        else RunScore.scorer_version == score.scorer_version,
    )
    return await session.scalar(query)


async def _scores(session: AsyncSession, run_id: str) -> list[ScoreOut]:
    query = select(RunScore).where(RunScore.run_id == run_id).order_by(RunScore.name, RunScore.scorer, RunScore.id)
    return [ScoreOut.model_validate(row) for row in (await session.scalars(query)).all()]
