"""
What a scoring run scores (`fact.core.scorers.ScoreTarget`): each scored run's facts, read from the database.

Its task (key, title, body and acceptance criteria), workflow, outcome, trigger, times, machine time and cost, its
outputs by key, its steps with their measures, structured answers and artifact keys (log, transcript, diff), and where its result is in each repository
(`TargetResult`): a live run's last pushed head, from its change set's PRs; a dry run's base and bundle, from its
`result` output. `GET /api/v1/runner/runs/{id}/score-targets` serves a scoring run's (`fact.api.routers.scoring`);
its start reads where the results are alone (`results_of_runs`).

The task's text is its mirror row's, an issue's or an internal task's (a benchmark task's copy among them), a scheduled
task's prompt file read as its page reads it: as it is now, since a run does not keep the text it was started with.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from fact.api.task_schedules import with_prompt_text
from fact.core.change_set_data import change_set_prs
from fact.core.dry_run import BASES_FIELD, BUNDLES_FIELD, RESULT_KEY
from fact.core.enums import StepExecutor, StepOutcome
from fact.core.models import Run, RunOutputRow, Step
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.scorers import ScoreTarget, TargetResult, TargetStep
from fact.core.settings import Settings
from fact.core.task_mirror_models import MirroredTask
from fact.core.tasks.github_fields import acceptance_criteria
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer


async def score_targets(settings: Settings, session: AsyncSession, run_ids: Sequence[str]) -> list[ScoreTarget]:
    """Return the facts of each run of `run_ids` that exists, in that order."""
    runs = {r.id: r for r in await session.scalars(select(Run).where(Run.id.in_(run_ids)))}
    outputs = await _outputs(session, run_ids)
    steps: dict[str, list[Step]] = {}
    query = select(Step).where(Step.run_id.in_(run_ids)).order_by(Step.queued_at, Step.started_at, Step.id)
    for step in await session.scalars(query):
        steps.setdefault(step.run_id, []).append(step)
    tasks = await _task_texts(settings, session, {r.task_key for r in runs.values()})
    return [
        _target(run, outputs.get(run.id, {}), steps.get(run.id, []), tasks.get(run.task_key.lower(), ("", "")))
        for run_id in run_ids
        if (run := runs.get(run_id)) is not None
    ]


async def results_of_runs(session: AsyncSession, run_ids: Sequence[str]) -> list[TargetResult]:
    """Return where each run's result is, in the order of `run_ids`, reading neither its steps nor its task."""
    outputs = await _outputs(session, run_ids)
    return [result for run_id in run_ids for result in results_of(outputs.get(run_id, {}))]


async def _outputs(session: AsyncSession, run_ids: Sequence[str]) -> dict[str, dict[str, RunOutputRow]]:
    """Return each run's outputs by key."""
    found: dict[str, dict[str, RunOutputRow]] = {}
    for row in await session.scalars(select(RunOutputRow).where(RunOutputRow.run_id.in_(run_ids))):
        found.setdefault(row.run_id, {})[row.key] = row
    return found


async def _task_texts(settings: Settings, session: AsyncSession, keys: set[str]) -> dict[str, tuple[str, str]]:
    """Return the title and the body of each task the mirror holds, by lower-cased key."""
    lowered = {key.lower() for key in keys}
    query = select(MirroredTask).where(func.lower(MirroredTask.key).in_(lowered)).options(undefer(MirroredTask.body))
    found: dict[str, tuple[str, str]] = {}
    for row in (await session.scalars(query)).all():
        body = row.body or ""
        if row.prompt is not None and row.project is not None:
            body = await with_prompt_text(settings, session, row.project, row.key, body)
        found[row.key.lower()] = (row.title, body)
    return found


def _target(run: Run, outputs: dict[str, RunOutputRow], steps: list[Step], task: tuple[str, str]) -> ScoreTarget:
    title, body = task
    ends = _next_starts(steps)
    return ScoreTarget(
        run_id=run.id,
        task_key=run.task_key,
        task_title=title,
        task_body=body,
        acceptance_criteria=acceptance_criteria(body),
        workflow=run.workflow_type,
        outcome=run.outcome,
        trigger=run.trigger,
        dry=run.dry,
        started_at=run.started_at,
        ended_at=run.ended_at,
        seconds=run.machine_seconds,
        cost_usd=run.cost_usd,
        outputs={
            o.key: {"output_type": o.output_type, "state": o.state, "url": o.url, "data": o.data}
            for o in outputs.values()
        },
        steps=[_step(s, ends.get(s.id)) for s in steps],
        results=results_of(outputs),
    )


def _next_starts(steps: list[Step]) -> dict[str, datetime]:
    """
    Return when the next attempt of its stage started, by step id.

    A step whose worker died stays open until its run ends, and is then given the run's end (`close_running_steps`): a
    stage runs one attempt at a time, so it was over by the start of the next.
    """
    found: dict[str, datetime] = {}
    later: dict[str, datetime] = {}
    for step in sorted(steps, key=lambda s: s.attempt, reverse=True):
        if step.stage_id in later:
            found[step.id] = later[step.stage_id]
        if step.started_at is not None:
            later[step.stage_id] = step.started_at
    return found


def _step(step: Step, next_start: datetime | None) -> TargetStep:
    seconds = None
    if step.started_at is not None and step.ended_at is not None:
        ended = step.ended_at if next_start is None else min(step.ended_at, next_start)
        seconds = max(ended - step.started_at, timedelta()).total_seconds()
    return TargetStep(
        stage_id=step.stage_id,
        name=step.name,
        attempt=step.attempt,
        executor=step.executor,
        outcome=step.outcome,
        harness=step.harness,
        model=step.model,
        seconds=seconds,
        tokens_in=step.tokens_in,
        tokens_out=step.tokens_out,
        cost_usd=step.cost_usd,
        turns=step.turns,
        answer=_answer(step),
        log=step.log_ref,
        transcript=step.transcript_ref,
        diff=step.changes_ref,
    )


def _answer(step: Step) -> dict[str, Any] | None:
    """Return an agent step's structured answer; a failed step's `error` alone, which the runner adds, is none."""
    outputs = step.outputs or {}
    failed_without = step.outcome == StepOutcome.FAILED_ERROR and outputs.keys() == {"error"}
    return None if step.executor != StepExecutor.AGENT or failed_without else outputs or None


def results_of(outputs: dict[str, RunOutputRow]) -> list[TargetResult]:
    """Where the run's result is per repository: its dry `result`'s bundles on their bases, else its PRs' heads."""
    result = outputs.get(RESULT_KEY)
    if result is not None and isinstance(data := result.data or {}, dict):
        bundles: dict[str, Any] = data.get(BUNDLES_FIELD) or {}
        bases: dict[str, Any] = data.get(BASES_FIELD) or {}
        return [
            TargetResult(full_name=name, base=str(base), bundle=str(bundles[name]) if name in bundles else None)
            for name, base in bases.items()
        ]
    change_set = outputs.get(CHANGE_SET_KEY)
    prs = change_set_prs(change_set.data) if change_set is not None else []
    found = {pr.repo: TargetResult(full_name=pr.repo, head=pr.head_sha) for pr in prs if pr.head_sha}
    return list(found.values())
