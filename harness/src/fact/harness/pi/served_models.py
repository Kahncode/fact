"""
The models that answered a Pi session, each with what its calls used (`HarnessResult.served_models`).

An assistant message's `model` is the one asked for; `responseModel` is the one that answered, set only when the two
differ, as on a router (OpenRouter's `openrouter/auto-code`), which picks a model for each request.
"""

from typing import Any

from fact.core.served_models import ServedModel
from fact.core.types import Usage

CUT_SHORT = frozenset({"error", "aborted"})  # the `stopReason` of a call that failed or was stopped


def summed(left: Usage, right: Usage) -> Usage:
    """Add two usages' tokens and costs; a cost is None only when neither has one."""
    costs = [u.cost_usd for u in (left, right) if u.cost_usd is not None]
    return Usage(
        tokens_in=left.tokens_in + right.tokens_in,
        tokens_out=left.tokens_out + right.tokens_out,
        cache_read_tokens=left.cache_read_tokens + right.cache_read_tokens,
        cache_write_tokens=left.cache_write_tokens + right.cache_write_tokens,
        cost_usd=sum(costs) if costs else None,
    )


def _answered_by(message: dict[str, Any], usage: Usage) -> str | None:
    """Return the model that answered a call; None when none did: it failed or was stopped before any answer."""
    if isinstance(served := message.get("responseModel"), str) and served:
        return served
    if message.get("stopReason") in CUT_SHORT and not (usage.tokens_in or usage.tokens_out):
        return None  # its `model` is only the one asked for, a router's name maybe
    asked = message.get("model")
    return asked if isinstance(asked, str) and asked else None


class ServedModels:
    """What each model that answered was called for, kept in the order they last answered."""

    def __init__(self) -> None:
        self._calls: dict[str, tuple[int, Usage]] = {}

    def add(self, message: dict[str, Any], usage: Usage) -> None:
        """Count one call, an assistant message with its usage, under the model that answered it."""
        if (model := _answered_by(message, usage)) is None:
            return
        calls, used = self._calls.pop(model, (0, Usage()))
        self._calls[model] = (calls + 1, summed(used, usage))

    def listed(self) -> list[ServedModel]:
        """Return every model that answered, the main one first: the most calls, the latest to answer on a tie."""
        latest_first = reversed(self._calls.items())
        return [
            ServedModel(
                model=model,
                calls=calls,
                **used.model_dump(include=set(ServedModel.model_fields) & set(Usage.model_fields)),
            )
            for model, (calls, used) in sorted(latest_first, key=lambda each: each[1][0], reverse=True)
        ]
