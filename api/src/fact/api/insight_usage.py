"""
Tokens and cost of steps (`TokenTotals`, `ModelUsage`), by the definitions of `fact.core.step_usage`, and their sums over days.

Finished steps only, as the cost and time of the stages (`fact.api.day_stages`). An unknown
cost is counted apart, never as 0.
"""

from collections.abc import Iterable, Sequence
from decimal import Decimal

from fact.api.insight_schemas import ModelUsage, TokenTotals
from fact.core.enums import StepStatus
from fact.core.models import Step
from fact.core.step_usage import StepCost, route, total


def step_cost(step: Step) -> StepCost:
    """
    Read what Insights count of one step row's usage: its tokens and its cost.

    Its duration counts apart, as machine time; its turns, peak context and name are not read (`day_compute.STEP_COLUMNS`).
    """
    return StepCost(
        stage=step.stage_id,
        attempt=step.attempt,
        route=route(step.harness, step.served_model or step.model),
        duration_s=None,
        tokens_in=step.tokens_in or 0,
        tokens_out=step.tokens_out or 0,
        cache_read=step.cache_read_tokens or 0,
        cache_write=step.cache_write_tokens or 0,
        cost=None if step.cost_usd is None else Decimal(step.cost_usd),
    )


def finished_steps(steps: Iterable[Step]) -> list[Step]:
    return [s for s in steps if s.status == StepStatus.FINISHED]


def token_totals(steps: Iterable[Step]) -> TokenTotals:
    """Sum the tokens of the finished steps among `steps`."""
    summed = total([step_cost(s) for s in finished_steps(steps)])
    return TokenTotals(
        uncached_input=summed.fresh_in,
        cache_read=summed.cache_read,
        cache_write=summed.cache_write,
        output=summed.tokens_out,
    )


def add_tokens(parts: Iterable[TokenTotals]) -> TokenTotals:
    summed = TokenTotals()
    for part in parts:
        summed.uncached_input += part.uncached_input
        summed.cache_read += part.cache_read
        summed.cache_write += part.cache_write
        summed.output += part.output
    return summed


def _model(harness: str | None, model: str | None, steps: Sequence[Step]) -> ModelUsage:
    summed = total([step_cost(s) for s in steps])
    return ModelUsage(
        harness=harness,
        model=model,
        steps=len(steps),
        tokens=token_totals(steps),
        cost_usd=summed.cost or Decimal(0),
        cost_unknown_steps=summed.unknown_costs,
    )


def model_usage(steps: Iterable[Step]) -> list[ModelUsage]:
    """
    One row per harness and model of the finished steps that ran one.

    The model is the one served, else (the harness reported none) the one the step's code asked for.
    """
    groups: dict[tuple[str | None, str | None], list[Step]] = {}
    for step in finished_steps(steps):
        model = step.served_model or step.model
        if step.harness or model:
            groups.setdefault((step.harness, model), []).append(step)
    return [_model(harness, model, group) for (harness, model), group in groups.items()]


def add_models(parts: Iterable[ModelUsage]) -> list[ModelUsage]:
    """Add up the rows of each harness and model, the most known cost first, then the most steps."""
    groups: dict[tuple[str | None, str | None], list[ModelUsage]] = {}
    for part in parts:
        groups.setdefault((part.harness, part.model), []).append(part)
    rows = [
        ModelUsage(
            harness=harness,
            model=model,
            steps=sum(p.steps for p in group),
            tokens=add_tokens(p.tokens for p in group),
            cost_usd=sum((p.cost_usd for p in group), Decimal(0)),
            cost_unknown_steps=sum(p.cost_unknown_steps for p in group),
        )
        for (harness, model), group in groups.items()
    ]
    return sorted(rows, key=lambda m: (-m.cost_usd, -m.steps, m.harness or "", m.model or ""))
