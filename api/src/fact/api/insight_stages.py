"""
How stages behave across runs (`StageInsight`).

Cost and machine time count finished steps only, as the run totals do (`fact.api.run_totals`); a cost the harness did
not report is counted apart, never as 0. The runs that failed at a stage and the runs by attempts there come from each
run's `RunFacts` (`fact.api.run_predicates`), which the Runs list filters by.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal

from fact.api.insight_schemas import AttemptRuns, StageInsight
from fact.api.insight_usage import token_totals
from fact.api.run_predicates import RunFacts
from fact.api.run_totals import step_machine_seconds
from fact.core.enums import RunOutcome, StepStatus
from fact.core.models import Run, Step

SUCCEEDED = (RunOutcome.SUCCEEDED, RunOutcome.NOTHING_TO_DO)
CENT_FRACTION = Decimal("0.000001")  # the precision `steps.cost_usd` stores


def per(total: Decimal, count: int) -> Decimal:
    return (total / count).quantize(CENT_FRACTION) if count else Decimal(0)


def utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)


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


def stage_insights(runs: Sequence[Run], steps: Sequence[Step], facts: Mapping[str, RunFacts]) -> list[StageInsight]:
    """Each stage `steps` ran, over `runs` (their `facts` known; more do no harm)."""
    by_stage: dict[str, list[Step]] = defaultdict(list)
    for step in steps:
        by_stage[step.stage_id].append(step)
    failures: dict[str, int] = defaultdict(int)
    tries: dict[str, list[int]] = defaultdict(list)
    for run in runs:
        found = facts.get(run.id)
        if found is None:
            continue
        if found.failed_stage is not None:
            failures[found.failed_stage] += 1
        for stage, count in found.attempts.items():
            tries[stage].append(count)
    labels = _labels(runs)
    return [
        _stage(stage, by_stage[stage], labels.get(stage, stage), failures[stage], tries[stage])
        for stage in _order(by_stage, runs)
    ]


def _stage(stage_id: str, steps: Sequence[Step], label: str, failed_runs: int, tries: Sequence[int]) -> StageInsight:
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
        attempt_runs=attempt_runs(tries),
    )


def attempt_runs(tries: Sequence[int]) -> AttemptRuns:
    """Count the stage's runs by how many attempts each made of it (`RunFacts.attempts`): 1, 2, 3, 4 or more."""
    counts = [0, 0, 0, 0]
    for attempts in tries:
        counts[min(attempts, len(counts)) - 1] += 1
    once, twice, three_times, four_or_more = counts
    return AttemptRuns(once=once, twice=twice, three_times=three_times, four_or_more=four_or_more)
