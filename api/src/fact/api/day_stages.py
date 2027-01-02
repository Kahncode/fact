"""
How a day's runs went through their stages: what its summary holds of each (`StageSums`, `StageValue`).

Cost and machine time count finished steps only, as the run totals do (`fact.api.run_totals`); a cost the harness did
not report is counted apart, never as 0. The run's failed stage is the Runs list's (`fact.api.run_predicates`), and a
run's attempts at a stage are its step rows there.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from decimal import Decimal

from fact.api.day_figures import StageSums, StageValue
from fact.api.insight_schemas import AttemptRuns
from fact.api.insight_usage import finished_steps, token_totals
from fact.api.run_predicates import RunFacts
from fact.api.run_totals import step_machine_seconds
from fact.api.unknown_costs import has_unknown_cost
from fact.core.models import Step


def stage_sums(steps: Sequence[Step], facts: Iterable[RunFacts]) -> list[StageSums]:
    """Sum each stage `steps` ran; `facts` are their runs'."""
    by_stage: dict[str, list[Step]] = defaultdict(list)
    for step in steps:
        by_stage[step.stage_id].append(step)
    failures = Counter(f.failed_stage for f in facts)
    return [_stage(stage, found, failures[stage]) for stage, found in by_stage.items()]


def _stage(stage_id: str, steps: Sequence[Step], failed_runs: int) -> StageSums:
    finished = finished_steps(steps)
    attempts = Counter(s.run_id for s in steps)
    return StageSums(
        stage_id=stage_id,
        runs=len(attempts),
        attempts=len(steps),
        retries=sum(1 for s in steps if s.attempt > 1),
        cost_usd=sum((Decimal(s.cost_usd) for s in finished if s.cost_usd is not None), Decimal(0)),
        cost_unknown_steps=sum(1 for s in finished if has_unknown_cost(s)),
        machine_seconds=sum(step_machine_seconds(s) for s in finished),
        failed_runs=failed_runs,
        tokens=token_totals(finished),
        attempt_runs=_attempt_runs(attempts.values()),
    )


def _attempt_runs(attempts: Iterable[int]) -> AttemptRuns:
    """Count the stage's runs by how many attempts each made of it: 1, 2, 3, 4 or more."""
    counts = [0, 0, 0, 0]
    for count in attempts:
        counts[min(count, len(counts)) - 1] += 1
    once, twice, three_times, four_or_more = counts
    return AttemptRuns(once=once, twice=twice, three_times=three_times, four_or_more=four_or_more)


def stage_values(steps: Sequence[Step]) -> dict[str, list[StageValue]]:
    """Return, by stage, its time and cost in each run that reached it: those of its finished steps, every attempt added."""
    pairs: dict[tuple[str, str], list[Step]] = defaultdict(list)
    for step in steps:
        pairs[step.stage_id, step.run_id].append(step)
    values: dict[str, list[StageValue]] = defaultdict(list)
    for (stage_id, _), attempts in pairs.items():
        finished = finished_steps(attempts)
        cost = sum((Decimal(s.cost_usd) for s in finished if s.cost_usd is not None), Decimal(0))
        unknown = any(has_unknown_cost(s) for s in finished)
        seconds = sum(step_machine_seconds(s) for s in finished)
        values[stage_id].append(StageValue(seconds, None if unknown else float(cost)))
    return dict(values)
