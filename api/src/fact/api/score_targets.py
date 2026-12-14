"""
What a scoring run scores (`fact.core.scorers.ScoreTarget`): each scored run's facts, read from the database.

Its task (key and title), workflow, outcome, trigger, times, machine time and cost, its outputs by key, its steps with
their measures and artifact keys (log, transcript, diff), and where its result is in each repository
(`TargetResult`): a live run's last pushed head, from its change set's PRs; a dry run's base and bundle, from its
`result` output. `GET /api/v1/runner/runs/{id}/score-targets` serves a scoring run's (`fact.api.routers.scoring`).
"""

from collections.abc import Sequence
from typing import Any

from fact.core.dry_run import BASES_FIELD, BUNDLES_FIELD, RESULT_KEY
from fact.core.models import Run, RunOutputRow, Step
from fact.core.run_output_keys import CHANGE_SET_KEY
from fact.core.scorers import ScoreTarget, TargetResult, TargetStep
from fact.core.task_mirror_models import MirroredTask
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def score_targets(session: AsyncSession, run_ids: Sequence[str]) -> list[ScoreTarget]:
    """Return the facts of each run of `run_ids` that exists, in that order."""
    runs = {r.id: r for r in await session.scalars(select(Run).where(Run.id.in_(run_ids)))}
    outputs: dict[str, list[RunOutputRow]] = {}
    for row in await session.scalars(select(RunOutputRow).where(RunOutputRow.run_id.in_(run_ids))):
        outputs.setdefault(row.run_id, []).append(row)
    steps: dict[str, list[Step]] = {}
    query = select(Step).where(Step.run_id.in_(run_ids)).order_by(Step.queued_at, Step.started_at, Step.id)
    for step in await session.scalars(query):
        steps.setdefault(step.run_id, []).append(step)
    keys = {r.task_key for r in runs.values()}
    titles = {t.key: t.title for t in await session.scalars(select(MirroredTask).where(MirroredTask.key.in_(keys)))}
    return [
        _target(run, outputs.get(run.id, []), steps.get(run.id, []), titles.get(run.task_key, ""))
        for run_id in run_ids
        if (run := runs.get(run_id)) is not None
    ]


def _target(run: Run, outputs: list[RunOutputRow], steps: list[Step], title: str) -> ScoreTarget:
    by_key = {o.key: o for o in outputs}
    return ScoreTarget(
        run_id=run.id,
        task_key=run.task_key,
        task_title=title,
        workflow=run.workflow_type,
        outcome=run.outcome,
        trigger=run.trigger,
        dry=run.dry,
        started_at=run.started_at,
        ended_at=run.ended_at,
        seconds=run.machine_seconds,
        cost_usd=run.cost_usd,
        outputs={
            o.key: {"output_type": o.output_type, "state": o.state, "url": o.url, "data": o.data} for o in outputs
        },
        steps=[_step(s) for s in steps],
        results=results_of(by_key),
    )


def _step(step: Step) -> TargetStep:
    seconds = None
    if step.started_at is not None and step.ended_at is not None:
        seconds = (step.ended_at - step.started_at).total_seconds()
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
        log=step.log_ref,
        transcript=step.transcript_ref,
        diff=step.changes_ref,
    )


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
    prs = (change_set.data or {}).get("prs") if change_set is not None else None
    found: dict[str, TargetResult] = {}
    for pr in prs or []:
        if isinstance(pr, dict) and pr.get("repo") and pr.get("head_sha"):
            found[str(pr["repo"])] = TargetResult(full_name=str(pr["repo"]), head=str(pr["head_sha"]))
    return list(found.values())
