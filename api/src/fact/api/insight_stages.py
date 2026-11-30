"""
How stages behave across runs (`StageInsight`) and the builds that ran a workflow (`BuildInsight`).

Cost and machine time count finished steps only, as the run totals do (`fact.api.run_totals`); a cost the harness did
not report is counted apart, never as 0. A failed run (`failed` or `needs_human`) failed at the stage of its last step
that ended any way but `passed`, else at its last step.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from decimal import Decimal

from fact.api.insight_schemas import BuildInsight, StageInsight
from fact.api.insight_usage import token_totals
from fact.api.run_totals import step_machine_seconds
from fact.core.enums import RunOutcome, RunStatus, StepOutcome, StepStatus
from fact.core.models import Run, Step

FAILED = (RunOutcome.FAILED, RunOutcome.NEEDS_HUMAN)
SUCCEEDED = (RunOutcome.SUCCEEDED, RunOutcome.NOTHING_TO_DO)
CENT_FRACTION = Decimal("0.000001")  # the precision `steps.cost_usd` stores
FLOOR = datetime.min.replace(tzinfo=UTC)


def per(total: Decimal, count: int) -> Decimal:
    return (total / count).quantize(CENT_FRACTION) if count else Decimal(0)


def _when(step: Step) -> datetime:
    moment = step.ended_at or step.started_at or step.queued_at
    if moment is None:
        return FLOOR
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def failed_stage(steps: Sequence[Step]) -> str | None:
    """Return the stage a failed run failed at: its last step not `passed`, else its last step; None without steps."""
    if not steps:
        return None
    ordered = sorted(steps, key=lambda s: (_when(s), s.attempt))
    bad = [s for s in ordered if s.outcome is not None and s.outcome != StepOutcome.PASSED]
    return (bad or ordered)[-1].stage_id


def _order(stage_ids: Iterable[str], runs: Sequence[Run]) -> list[str]:
    """Order the stages by manifest (the newest run's first), then the ones no manifest names, by id."""
    order: dict[str, int] = {}
    for run in sorted(runs, key=lambda r: r.created_at, reverse=True):
        for stage in run.manifest or []:
            order.setdefault(stage.get("id"), len(order))
    return sorted(set(stage_ids), key=lambda s: (order.get(s, len(order)), s))


def _labels(runs: Sequence[Run]) -> dict[str, str]:
    labels: dict[str, str] = {}
    for run in sorted(runs, key=lambda r: r.created_at, reverse=True):
        for stage in run.manifest or []:
            if isinstance(stage.get("label"), str):
                labels.setdefault(stage.get("id"), stage["label"])
    return labels


def stage_insights(runs: Sequence[Run], steps: Sequence[Step]) -> list[StageInsight]:
    by_stage: dict[str, list[Step]] = defaultdict(list)
    by_run: dict[str, list[Step]] = defaultdict(list)
    for step in steps:
        by_stage[step.stage_id].append(step)
        by_run[step.run_id].append(step)
    failures: dict[str, int] = defaultdict(int)
    for run in runs:
        if run.outcome in FAILED and (stage := failed_stage(by_run.get(run.id, []))) is not None:
            failures[stage] += 1
    labels = _labels(runs)
    return [
        _stage(stage, by_stage[stage], labels.get(stage, stage), failures[stage]) for stage in _order(by_stage, runs)
    ]


def _stage(stage_id: str, steps: Sequence[Step], label: str, failed_runs: int) -> StageInsight:
    finished = [s for s in steps if s.status == StepStatus.FINISHED]
    runs = len({s.run_id for s in steps})
    cost = sum((Decimal(s.cost_usd) for s in finished if s.cost_usd is not None), Decimal(0))
    seconds = sum(step_machine_seconds(s) for s in finished)
    return StageInsight(
        stage_id=stage_id,
        label=label,
        runs=runs,
        attempts=len(steps),
        retries=sum(1 for s in steps if s.attempt > 1),
        cost_usd=cost,
        cost_unknown_steps=sum(1 for s in finished if s.harness is not None and s.cost_usd is None),
        cost_per_run_usd=per(cost, runs),
        machine_seconds=seconds,
        machine_seconds_per_run=seconds / runs if runs else 0.0,
        failed_runs=failed_runs,
        tokens=token_totals(finished),
    )


def _newest(group: Sequence[Run], field: str) -> str | None:
    """Return the newest recorded value of `field` among the runs, else None."""
    recorded = [r for r in group if getattr(r, field) is not None]
    return getattr(max(recorded, key=lambda r: (r.created_at, r.id)), field) if recorded else None


def build_insights(runs: Sequence[Run]) -> list[BuildInsight]:
    """One row per `worker_version`, the most runs first, then by version."""
    by_build: dict[str | None, list[Run]] = defaultdict(list)
    for run in runs:
        by_build[run.worker_version].append(run)
    rows = []
    for version, group in by_build.items():
        finished = sum(1 for r in group if r.status == RunStatus.FINISHED)
        succeeded = sum(1 for r in group if r.outcome in SUCCEEDED)
        rate = succeeded / finished if finished else None
        rows.append(
            BuildInsight(
                worker_version=version,
                fact_version=_newest(group, "fact_version"),
                config_version=_newest(group, "config_version"),
                home_sha=_newest(group, "home_sha"),
                runs=len(group),
                finished=finished,
                succeeded=succeeded,
                success_rate=rate,
            )
        )
    return sorted(rows, key=lambda b: (-b.runs, b.worker_version or ""))
