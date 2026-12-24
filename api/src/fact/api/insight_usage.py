"""
Tokens and cost over the window's steps (`TokenTotals`, `ModelUsage`), by the definitions of `fact.core.step_usage`.

Finished steps only, as the cost and time of the stages (`fact.api.insight_stages`). Only what a harness reported
counts: a cost it did not report is counted apart, never as 0.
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

    Its duration counts apart, as machine time; its turns, peak context and name are not read (`insights.STEP_COLUMNS`).
    """
    return StepCost(
        stage=step.stage_id,
        attempt=step.attempt,
        route=route(step.harness, step.model),
        duration_s=None,
        tokens_in=step.tokens_in or 0,
        tokens_out=step.tokens_out or 0,
        cache_read=step.cache_read_tokens or 0,
        cache_write=step.cache_write_tokens or 0,
        cost=None if step.cost_usd is None else Decimal(step.cost_usd),
    )


def finished(steps: Iterable[Step]) -> list[Step]:
    return [s for s in steps if s.status == StepStatus.FINISHED]


def token_totals(steps: Iterable[Step]) -> TokenTotals:
    """Sum the tokens of the finished steps among `steps`."""
    summed = total([step_cost(s) for s in finished(steps)])
    return TokenTotals(
        uncached_input=summed.fresh_in,
        cache_read=summed.cache_read,
        cache_write=summed.cache_write,
        output=summed.tokens_out,
    )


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
    One row per harness and model of the finished agent steps, the most known cost first, then the most steps.

    The model is the one served, else (the harness reported none) the one the step's code asked for.
    """
    groups: dict[tuple[str | None, str | None], list[Step]] = {}
    for step in finished(steps):
        model = step.served_model or step.model
        if step.harness or model:
            groups.setdefault((step.harness, model), []).append(step)
    rows = [_model(harness, model, group) for (harness, model), group in groups.items()]
    return sorted(rows, key=lambda m: (-m.cost_usd, -m.steps, m.harness or "", m.model or ""))
