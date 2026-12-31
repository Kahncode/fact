"""What a finished step's row is sent from its result (`PATCH /steps/{step_id}`, `fact.worker.step_api`)."""

from typing import Any

from fact.core.enums import StepOutcome
from fact.core.types import StepResult, Usage


def usage_fields(usage: Usage) -> dict[str, Any]:
    """Return the step's usage as its harness or its script reported it; an unknown cost is sent as an explicit null, never 0."""
    return {
        "tokens_in": usage.tokens_in,
        "tokens_out": usage.tokens_out,
        "cache_read_tokens": usage.cache_read_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
        "cost_usd": None if usage.cost_usd is None else str(usage.cost_usd),
        "usage_partial": usage.partial,
        "turns": usage.turns,
        "peak_context_tokens": usage.peak_context_tokens,
    }


def recorded_outputs(result: StepResult) -> dict[str, Any]:
    """
    Return the outputs the step's row gets: a failed step's also say why, its summary as `error`, unless they do.

    The row alone: the result the workflow receives keeps the step's own outputs.
    """
    if result.outcome != StepOutcome.FAILED_ERROR or not result.summary or "error" in result.outputs:
        return result.outputs
    return {**result.outputs, "error": result.summary}
