"""
A workflow's headline numbers and its time day by day (`docs/spec/11-ui-and-notifications.md`, Workflow dashboard).

Total time is a run's `ended_at - started_at`, machine time its `machine_seconds`, waiting time its
`human_wait_seconds`. A stage's time in a run is the machine time of its finished steps, every attempt added
(`fact.api.run_totals.step_machine_seconds`). Percentiles interpolate linearly between the two nearest values.
"""

from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal

from fact.api.insight_schemas import Figures, Spread, StageDay, TimeDay
from fact.api.insight_stages import SUCCEEDED, per, utc
from fact.api.run_totals import step_machine_seconds
from fact.core.enums import RunStatus, StepStatus
from fact.core.models import Run, Step

MEDIAN, LOW, HIGH = 0.5, 0.25, 0.75


def quantile(values: Sequence[float], q: float) -> float:
    """Return the `q` quantile of non-empty `values`, interpolating linearly between the two nearest."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    below = int(position)
    above = min(below + 1, len(ordered) - 1)
    return ordered[below] + (ordered[above] - ordered[below]) * (position - below)


def median(values: Sequence[float]) -> float | None:
    return quantile(values, MEDIAN) if values else None


def spread(values: Sequence[float]) -> Spread | None:
    if not values:
        return None
    return Spread(median=quantile(values, MEDIAN), p25=quantile(values, LOW), p75=quantile(values, HIGH))


def total_seconds(run: Run) -> float | None:
    if run.started_at is None or run.ended_at is None:
        return None
    return (utc(run.ended_at) - utc(run.started_at)).total_seconds()


def success_rate(runs: Sequence[Run]) -> float | None:
    """Return the runs that succeeded (`succeeded` or `nothing_to_do`) over the finished ones; None while none finished."""
    finished = sum(1 for r in runs if r.status == RunStatus.FINISHED)
    return sum(1 for r in runs if r.outcome in SUCCEEDED) / finished if finished else None


def median_total(runs: Sequence[Run]) -> float | None:
    return median([t for r in runs if (t := total_seconds(r)) is not None])


def attempts_per_stage(steps: Sequence[Step]) -> float | None:
    """Every attempt over the run-stage pairs that have one: a step row is one attempt of one stage in one run."""
    pairs = {(s.run_id, s.stage_id) for s in steps}
    return len(steps) / len(pairs) if pairs else None


def figures(runs: Sequence[Run], steps: Sequence[Step]) -> Figures:
    finished = [r for r in runs if r.status == RunStatus.FINISHED]
    known = [r for r in finished if r.cost_unknown_steps == 0]
    cost = sum((Decimal(r.cost_usd) for r in known), Decimal(0))
    return Figures(
        runs=len(runs),
        success_rate=success_rate(runs),
        median_total_seconds=median_total(runs),
        median_machine_seconds=median([r.machine_seconds for r in finished]),
        cost_per_run_usd=per(cost, len(known)) if known else None,
        cost_unknown_runs=len(finished) - len(known),
        attempts_per_stage=attempts_per_stage(steps),
    )


def _by_end_day(runs: Sequence[Run]) -> dict[date, list[Run]]:
    days: dict[date, list[Run]] = defaultdict(list)
    for run in runs:
        if run.ended_at is not None:
            days[utc(run.ended_at).date()].append(run)
    return days


def time_days(days: Sequence[date], ended: Sequence[Run]) -> list[TimeDay]:
    """One entry per day, over the runs that ended on it."""
    by_day = _by_end_day(ended)

    def of(runs: Sequence[Run], value: Callable[[Run], float | None]) -> Spread | None:
        return spread([v for r in runs if (v := value(r)) is not None])

    return [
        TimeDay(
            day=day,
            runs=len(runs := by_day.get(day, [])),
            total_seconds=of(runs, total_seconds),
            machine_seconds=of(runs, lambda r: r.machine_seconds),
            waiting_seconds=of(runs, lambda r: r.human_wait_seconds),
        )
        for day in days
    ]


def stage_seconds(steps: Sequence[Step]) -> dict[tuple[str, str], float]:
    """Each (run, stage) pair's time: the machine time of its finished steps, every attempt added."""
    seconds: dict[tuple[str, str], float] = defaultdict(float)
    for step in steps:
        finished = step.status == StepStatus.FINISHED
        seconds[step.run_id, step.stage_id] += step_machine_seconds(step) if finished else 0.0
    return seconds


def stage_days(days: Sequence[date], ended: Sequence[Run], steps: Sequence[Step]) -> dict[str, list[StageDay]]:
    """For each stage, one entry per day: its time per run over the runs that ended that day and reached it."""
    end_day = {r.id: utc(r.ended_at).date() for r in ended if r.ended_at is not None}
    values: dict[str, dict[date, list[float]]] = defaultdict(lambda: defaultdict(list))
    for (run_id, stage_id), seconds in stage_seconds(steps).items():
        if run_id in end_day:
            values[stage_id][end_day[run_id]].append(seconds)
    return {
        stage_id: [StageDay(day=day, seconds=spread(by_day.get(day, []))) for day in days]
        for stage_id, by_day in values.items()
    }
