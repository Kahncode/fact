"""
Scoring runs' starts (`docs/spec/experiments.md`, Scorers; Background runs and slots).

Whenever a scorer has waiting runs (`fact.api.scorer_waits`) and its task has no run going, a scoring run starts on the
oldest, up to its `batch` (the exposed runs of the experiments its project declares that list it among them): a dry run of its scorer task through `start_task`, the scored runs in `RunInput.scores_runs`
and on its row, trigger `score`. Its workspace starts where its scored runs' results are (`scoring_dry`): each
repository at the first result one of them left there (else its default branch's head), its clone holding every one
of their commits, so `checkout_result` moves between them.

A scoring run is a *background run*: `start_next` starts one (`start_scoring`) only when no ready task and no run
asking for its slot back waits in its pool, one per call, so it never delays real work. A scorer task keeps one run at
a time, as every task: the next batch starts once this one ended (`run_ended` fills the pool again). It is held as
every task is (`scoring_hold`): once `concurrency.max_failed_runs` scoring runs failed in a row (the failure cap, which
`run_ended` writes as `fact:needs-human` on its row), or while it carries that label, no scoring run starts, so a
scorer that keeps failing never starts again and again.
"""

from collections.abc import Sequence

from fact.api.dry_start import DryStart
from fact.api.experiments import declared
from fact.api.failure_cap import held_runs
from fact.api.mirror.store import find
from fact.api.projects import registered_ref
from fact.api.routers.run_start import RunStart, RunStarted, start_task
from fact.api.run_counts import run_histories
from fact.api.run_start import active_run_id
from fact.api.score_targets import score_targets
from fact.api.scorer_waits import waiting_runs
from fact.core.dry_run import is_sha
from fact.core.holds import NEEDS_HUMAN
from fact.core.logging import get_logger
from fact.core.models import Project
from fact.core.run_history import newest_counted, run_history_hold
from fact.core.scorers import ScorerRow, ScoreTarget
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import State

log = get_logger(__name__)


def scoring_dry(targets: Sequence[ScoreTarget]) -> DryStart:
    """Return a scoring run's start: each repository's first result as its base, and every result's commits."""
    bases: dict[str, str] = {}
    results: dict[str, list[str]] = {}
    for target in targets:
        for result in target.results:
            shas = [sha for sha in (result.head, result.base) if sha and is_sha(sha)]
            if shas:
                bases.setdefault(result.full_name, shas[0])
            held = results.setdefault(result.full_name, [])
            held += [sha for sha in shas if sha not in held]
    return DryStart(base_sha=bases, results=results)


async def start_scoring(state: State, projects: Sequence[str]) -> RunStarted | None:
    """Start one scoring run of a scorer of `projects` with waiting runs and no run going; None when none did."""
    async with state.sessions() as session:
        query = (
            select(ScorerRow, Project.name)
            .join(Project, Project.id == ScorerRow.project_id)
            .where(Project.name.in_(projects), ScorerRow.deleted_at.is_(None))
            .order_by(Project.name, ScorerRow.name)
        )
        scorers = [(row[0], row[1]) for row in await session.execute(query)]
    for scorer, project in scorers:
        started = await _start_one(state, scorer, project)
        if started is not None:
            return started
    return None


async def scoring_hold(session: AsyncSession, scorer: ScorerRow, project: str, max_failed: int) -> str:
    """Why the scorer's task takes no scoring run now, as `scheduler_refusal` holds every task; "" if it takes one."""
    if await active_run_id(session, project, scorer.task_key) is not None:
        return "a run in progress"
    history = (await run_histories(session, project, scorer.task_key)).get((project, scorer.task_key), [])
    offered, failed, hold = run_history_hold(history, max_failed)
    if not offered:
        return "a run in progress"
    last = newest_counted(history)
    if hold and last and last.run_id not in await held_runs(session, [last.run_id]):
        return f"failed {failed} runs in a row"
    task = await find(session, scorer.task_key)
    if task is not None and NEEDS_HUMAN.lower() in (label.lower() for label in task.labels):
        return f"carries {NEEDS_HUMAN}"
    return ""


async def listing(state: State, session: AsyncSession, scorer: ScorerRow, project: str) -> list[str]:
    """Return the experiments the project declares that list the scorer: their exposed runs wait for it."""
    ref = await registered_ref(session, project)
    experiments = await declared(state.settings, ref) if ref is not None else None
    return [name for name, config in (experiments or {}).items() if scorer.name in config.scorers]


async def _start_one(state: State, scorer: ScorerRow, project: str) -> RunStarted | None:
    async with state.sessions() as session:
        if await scoring_hold(session, scorer, project, state.settings.concurrency.max_failed_runs):
            return None
        runs = await waiting_runs(session, scorer, experiments=await listing(state, session, scorer, project))
        if not runs:
            return None
        dry = scoring_dry(await score_targets(session, runs))
    body = RunStart(task_key=scorer.task_key, project=project)
    try:
        async with state.sessions() as session:
            started = await start_task(state, body, session, dry=dry, scores_runs=runs)
    except HTTPException as exc:  # refused (its project refused, Temporal down): the next call tries again
        log.warning("scoring_start_refused", scorer=scorer.name, project=project, detail=exc.detail)
        return None
    log.info("scoring_run_started", scorer=scorer.name, project=project, run_id=started.run_id, runs=len(runs))
    return started
