"""
Scoring runs' starts (`docs/spec/experiments.md`, Scorers; Background runs and slots).

Whenever a scorer has waiting runs (`fact.api.scorer_waits`) and its task has no run going, a scoring run starts on the
oldest, up to its `batch`: a dry run of its scorer task through `start_task`, the scored runs in `RunInput.scores_runs`
and on its row, trigger `score`. Its workspace starts where its scored runs' results are (`scoring_dry`): each
repository at the first result one of them left there (else its default branch's head), its clone holding every one
of their commits, so `checkout_result` moves between them.

A scoring run is a *background run*: `start_next` starts one (`start_scoring`) when no ready task waits, or on the start
kept for one (`fact.core.scheduler.BackgroundTurn`), one per call, and never while a run asks for its slot back. A
scorer task keeps one run at a time, as every task: the next batch starts once this one ended (`run_ended` fills the pool again). It is held as
every task is (`fact.api.background_waiting.scoring_hold`): once `concurrency.max_failed_runs` scoring runs failed in a row (the failure cap, which
`run_ended` writes as `fact:needs-human` on its row), or while it carries that label, no scoring run starts, so a
scorer that keeps failing never starts again and again.
"""

from collections.abc import Sequence

from fact.api.background_waiting import live_scorers, scoring_hold
from fact.api.dry_start import DryStart
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.api.score_targets import results_of_runs
from fact.api.scorer_waits import advance_sample, waiting_runs
from fact.core.dry_run import is_sha
from fact.core.logging import get_logger
from fact.core.scorers import ScorerRow, TargetResult
from fastapi import HTTPException
from starlette.datastructures import State

log = get_logger(__name__)


def scoring_dry(found: Sequence[TargetResult]) -> DryStart:
    """Return a scoring run's start: each repository's first result of `found` as its base, and every one's commits."""
    bases: dict[str, str] = {}
    results: dict[str, list[str]] = {}
    for result in found:
        shas = [sha for sha in (result.head, result.base) if sha and is_sha(sha)]
        if shas:
            bases.setdefault(result.full_name, shas[0])
        held = results.setdefault(result.full_name, [])
        held += [sha for sha in shas if sha not in held]
    return DryStart(base_sha=bases, results=results)


async def start_scoring(state: State, projects: Sequence[str]) -> RunStarted | None:
    """Start one scoring run of a scorer of `projects` with waiting runs and no run going; None when none did."""
    async with state.sessions() as session:
        scorers = await live_scorers(session, projects)
    for scorer, project in scorers:
        started = await _start_one(state, scorer, project)
        if started is not None:
            return started
    return None


async def _start_one(state: State, scorer: ScorerRow, project: str) -> RunStarted | None:
    async with state.sessions() as session:
        if await scoring_hold(session, scorer, project, state.settings.concurrency.max_failed_runs):
            return None
        row = await session.get(ScorerRow, scorer.id)
        if row is None:  # its project was deleted meanwhile
            return None
        await advance_sample(session, row)
        runs = await waiting_runs(session, row)
        if not runs:
            return None
        dry = scoring_dry(await results_of_runs(session, runs))
    body = RunStart(task_key=scorer.task_key, project=project)
    try:
        async with state.sessions() as session:
            started = await start_task(state, body, session, dry=dry, scores_runs=runs)
    except HTTPException as exc:  # refused (its project refused, Temporal down): the next call tries again
        log.warning("scoring_start_refused", scorer=scorer.name, project=project, detail=exc.detail)
        return None
    log.info("scoring_run_started", scorer=scorer.name, project=project, run_id=started.run_id, runs=len(runs))
    return started
