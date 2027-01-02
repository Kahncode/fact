"""How stages behave across runs (`StageInsight`): the sums of the days' (`fact.api.day_stages`)."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from decimal import Decimal

from fact.api.day_figures import StageSums, Summary, newest_first
from fact.api.insight_schemas import AttemptRuns, StageInsight
from fact.api.insight_usage import add_tokens

CENT_FRACTION = Decimal("0.000001")  # the precision `steps.cost_usd` stores


def per(total: Decimal, count: int) -> Decimal:
    return (total / count).quantize(CENT_FRACTION) if count else Decimal(0)


def stage_insights(summaries: Iterable[Summary]) -> list[StageInsight]:
    """Add up each stage a run reached: in the order the newest run recorded them, then the ones none did, by id."""
    parts: dict[str, list[StageSums]] = defaultdict(list)
    order: dict[str, int] = {}
    labels: dict[str, str] = {}
    for summary in newest_first(summaries):
        for stage in summary.sums.stages:
            parts[stage.stage_id].append(stage)
        for name in summary.sums.stage_names:
            order.setdefault(name.stage_id, len(order))
            if name.label is not None:
                labels.setdefault(name.stage_id, name.label)
    ordered = sorted(parts, key=lambda s: (order.get(s, len(order)), s))
    return [_stage(stage, labels.get(stage, stage), parts[stage]) for stage in ordered]


def _stage(stage_id: str, label: str, parts: Sequence[StageSums]) -> StageInsight:
    runs = sum(p.runs for p in parts)
    cost = sum((p.cost_usd for p in parts), Decimal(0))
    seconds = sum(p.machine_seconds for p in parts)
    return StageInsight(
        stage_id=stage_id,
        label=label,
        runs=runs,
        attempts=sum(p.attempts for p in parts),
        retries=sum(p.retries for p in parts),
        cost_usd=cost,
        cost_unknown_steps=sum(p.cost_unknown_steps for p in parts),
        cost_per_run_usd=per(cost, runs),
        machine_seconds=seconds,
        machine_seconds_per_run=seconds / runs if runs else 0.0,
        failed_runs=sum(p.failed_runs for p in parts),
        tokens=add_tokens(p.tokens for p in parts),
        attempt_runs=AttemptRuns(
            once=sum(p.attempt_runs.once for p in parts),
            twice=sum(p.attempt_runs.twice for p in parts),
            three_times=sum(p.attempt_runs.three_times for p in parts),
            four_or_more=sum(p.attempt_runs.four_or_more for p in parts),
        ),
    )
