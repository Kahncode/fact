"""
A workflow's headline numbers and its time day by day, from its day summaries (`docs/spec/ui-insights.md`, Workflow dashboard).

Total time is a run's start to its end, machine time its `machine_seconds`, waiting time its `human_wait_seconds`, cost
its `cost_usd` when every step that ran a model reported one (an unknown cost is never 0, only counted). A stage's time
and cost in a run are those of its finished steps, every attempt added. Medians and percentiles are taken over the
finished runs themselves (`fact.api.day_figures.RunValues`), never over the days' own, and interpolate linearly between
the two nearest values.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal

from fact.api.day_figures import RunValue, StageValue, ValuedSummary
from fact.api.insight_schemas import Figures, Spread, StageDay, TimeDay
from fact.api.insight_stages import per

MEDIAN, LOW, HIGH = 0.5, 0.25, 0.75


def quantile(values: Sequence[float], q: float) -> float:
    """Return the `q` quantile of non-empty `values`, interpolating linearly between the two nearest."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    below = int(position)
    above = min(below + 1, len(ordered) - 1)
    return ordered[below] + (ordered[above] - ordered[below]) * (position - below)


def _known(values: Iterable[float | None]) -> list[float]:
    return [v for v in values if v is not None]


def _median(values: Iterable[float | None]) -> float | None:
    known = _known(values)
    return quantile(known, MEDIAN) if known else None


def _spread(values: Iterable[float | None]) -> Spread | None:
    known = _known(values)
    if not known:
        return None
    return Spread(median=quantile(known, MEDIAN), p25=quantile(known, LOW), p75=quantile(known, HIGH))


def _runs(summaries: Iterable[ValuedSummary]) -> list[RunValue]:
    return [run for s in summaries for run in s.values.runs]


def figures(summaries: Sequence[ValuedSummary]) -> Figures:
    sums, runs = [s.sums for s in summaries], _runs(summaries)
    finished = sum(s.finished for s in sums)
    known = sum(s.known_cost_runs for s in sums)
    cost = sum((s.known_cost_usd for s in sums), Decimal(0))
    stages = [stage for s in sums for stage in s.stages]
    reached = sum(stage.runs for stage in stages)
    return Figures(
        runs=sum(s.runs for s in sums),
        success_rate=sum(s.succeeded for s in sums) / finished if finished else None,
        median_total_seconds=_median(r.total_seconds for r in runs),
        median_machine_seconds=_median(r.machine_seconds for r in runs),
        cost_per_run_usd=per(cost, known) if known else None,
        cost_unknown_runs=finished - known,
        attempts_per_stage=sum(stage.attempts for stage in stages) / reached if reached else None,
    )


def _by_day(summaries: Iterable[ValuedSummary]) -> dict[date, list[ValuedSummary]]:
    days: dict[date, list[ValuedSummary]] = defaultdict(list)
    for summary in summaries:
        days[summary.day].append(summary)
    return days


def time_days(days: Sequence[date], summaries: Iterable[ValuedSummary]) -> list[TimeDay]:
    """One entry per day, over the finished runs created on it."""
    by_day = _by_day(summaries)
    return [_time_day(day, _runs(by_day.get(day, []))) for day in days]


def _time_day(day: date, runs: Sequence[RunValue]) -> TimeDay:
    known = _known(r.cost_usd for r in runs)
    return TimeDay(
        day=day,
        runs=len(runs),
        total_seconds=_spread(r.total_seconds for r in runs),
        machine_seconds=_spread(r.machine_seconds for r in runs),
        waiting_seconds=_spread(r.waiting_seconds for r in runs),
        cost_usd=_spread(known),
        cost_unknown_runs=len(runs) - len(known),
        cost_runs=len(known),
    )


def _stage_day(day: date, values: Sequence[StageValue]) -> StageDay:
    return StageDay(
        day=day,
        runs=len(values),
        seconds=_spread(v.seconds for v in values),
        cost_usd=_spread(v.cost_usd for v in values),
        cost_unknown_runs=sum(1 for v in values if v.cost_usd is None),
    )


def stage_days(stage_id: str, days: Sequence[date], summaries: Iterable[ValuedSummary]) -> list[StageDay]:
    """One entry per day: the stage's time and cost per run over the finished runs created that day that reached it."""
    by_day = _by_day(summaries)
    return [
        _stage_day(day, [value for s in by_day.get(day, []) for value in s.values.stages.get(stage_id, [])])
        for day in days
    ]
