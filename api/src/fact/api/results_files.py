"""
The runs a results chat's agent may read (`fact.core.results_files`): the newest ended ones of the chat's subject.

A comparison's are those that count for it; an experiment's, the live runs exposed to it, as its analysis reads them; a
benchmark task's, those of its points. Each run's agent steps with a transcript are listed, `MAX_TRANSCRIPTS` over all
of them: every run's last step before any run's one before, so no run goes unread for the first ones' sake.
"""

from collections.abc import Sequence
from itertools import zip_longest
from typing import Any

from fact.api.comparison_runs import counted_runs, scope_by_id
from fact.api.counted_runs import counts_as_run
from fact.api.experiments import ended_exposed, latest_scores
from fact.core.benchmarks import BenchmarkPoint, BenchmarkRun
from fact.core.comparisons import Comparison
from fact.core.enums import RunOutcome, RunStatus, StepExecutor
from fact.core.experiments import DEFAULT_VARIANT
from fact.core.exposures import RunExposure
from fact.core.models import Project, Run, Step
from fact.core.results_files import MAX_RUNS, MAX_TRANSCRIPTS, ResultsRun, ResultsRuns, ResultsStep
from fact.core.tasks import ResultsChatKey, ResultsSubject, internal_key
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

_COLUMNS = (Run.id, Run.task_key, Run.outcome, Run.cost_usd, Run.machine_seconds)


async def _arms(session: AsyncSession, project: Project, chat: ResultsChatKey) -> list[tuple[str, str]]:
    """Return the subject's newest ended runs, each with its arm, the newest first: one more than `MAX_RUNS` at most."""
    if chat.subject == ResultsSubject.COMPARISON:
        row = await session.get(Comparison, int(chat.name))
        if row is None or row.project_id != project.id:
            return []
        counted = [run for run in await counted_runs(session, [await scope_by_id(session, row.id)]) if run.ended]
        return [(run.run_id, run.arm) for run in counted[::-1][: MAX_RUNS + 1]]
    query = (
        _exposed_runs(project, chat.name) if chat.subject == ResultsSubject.EXPERIMENT else _point_runs(project, chat)
    )
    return [(run_id, arm) for run_id, arm in await session.execute(query.limit(MAX_RUNS + 1))]


def _exposed_runs(project: Project, experiment: str) -> Select[str, Any]:
    return (
        select(Run.id, RunExposure.variant)
        .join(RunExposure, RunExposure.run_id == Run.id)
        .where(*ended_exposed(project, experiment))
        .order_by(Run.ended_at.desc(), Run.id.desc())
    )


def _point_runs(project: Project, chat: ResultsChatKey) -> Select[str, Any]:
    variant = Run.forced_experiment + ": " + Run.forced_variant  # which experiment's: a task serves several
    return (
        select(Run.id, func.coalesce(variant, DEFAULT_VARIANT))
        .join(BenchmarkRun, BenchmarkRun.run_id == Run.id)
        .join(BenchmarkPoint, BenchmarkPoint.id == BenchmarkRun.point_id)
        .where(
            BenchmarkPoint.project_id == project.id,
            BenchmarkPoint.task_key == internal_key(project.name, chat.name),
            Run.status == RunStatus.FINISHED,
            Run.outcome.is_distinct_from(RunOutcome.STOPPED),
            counts_as_run(),
        )
        .order_by(Run.created_at.desc(), Run.id.desc())
    )


async def _steps(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, list[ResultsStep]]:
    """Return each run's agent steps with a transcript, the last first."""
    query = (
        select(Step.run_id, Step.id, Step.stage_id, Step.attempt)
        .where(Step.run_id.in_(run_ids), Step.executor == StepExecutor.AGENT, Step.transcript_ref.is_not(None))
        .order_by(Step.started_at.desc(), Step.id.desc())
    )
    found: dict[str, list[ResultsStep]] = {run_id: [] for run_id in run_ids}
    for run_id, step_id, stage, attempt in await session.execute(query):
        found[run_id].append(ResultsStep(id=step_id, stage=stage, attempt=attempt))
    return found


def _listed(steps: dict[str, list[ResultsStep]]) -> set[str]:
    """Return the ids of the steps whose transcript is written: each run's last, then each one's before it, and so on."""
    in_turn = [step.id for each in zip_longest(*steps.values()) for step in each if step is not None]
    return set(in_turn[:MAX_TRANSCRIPTS])


async def results_runs(session: AsyncSession, project: Project, chat: ResultsChatKey) -> ResultsRuns:
    """Return the runs of the chat's subject its agent reads (module docstring)."""
    arms = await _arms(session, project, chat)
    kept = dict(arms[:MAX_RUNS])
    rows = await session.scalars(select(Run).where(Run.id.in_(kept)).options(load_only(*_COLUMNS)))
    by_id = {run.id: run for run in rows}
    steps, scores = await _steps(session, list(kept)), await latest_scores(session, list(kept))
    listed = _listed(steps)
    return ResultsRuns(
        runs=[
            ResultsRun(
                id=run_id,
                arm=arm,
                task_key=by_id[run_id].task_key,
                outcome=by_id[run_id].outcome,
                cost_usd=float(by_id[run_id].cost_usd),
                machine_seconds=by_id[run_id].machine_seconds,
                scores=scores.get(run_id, {}),
                steps=[step for step in reversed(steps[run_id]) if step.id in listed],
                steps_left_out=sum(step.id not in listed for step in steps[run_id]),
            )
            for run_id, arm in kept.items()
        ],
        more=len(arms) > MAX_RUNS,
    )


async def results_step(session: AsyncSession, project: Project, chat: ResultsChatKey, step_id: str) -> Step | None:
    """Return agent step `step_id` when it is of one of the subject's listed runs; None for any other."""
    step = await session.get(Step, step_id)
    if step is None or step.executor != StepExecutor.AGENT or step.transcript_ref is None:
        return None
    return step if step.run_id in dict((await _arms(session, project, chat))[:MAX_RUNS]) else None
