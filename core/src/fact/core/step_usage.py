"""
A run's usage per step attempt and its totals: the one definition Insights and the UI share.

A cost neither reported by the harness or the script nor estimated (Codex's) is None (unknown), never 0, left out of the totals, which
count the steps that ran a model without one. A step's model is the main one that answered, else the one its code asked for, after
its provider when its code names one. Uncached input is the prompt tokens neither read from nor written to the
cache; peak context totals as the largest step's, never a sum. The UI mirrors this in `web/src/lib/usage.ts`, and both
are tested against the same case (`web/src/test/usage-case.json`).
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

NONE = "—"  # the route of a step that ran no model


def route(harness: str | None, model: str | None, provider: str | None = None) -> str:
    """`harness / provider · model`, without the parts that are unknown, or `—` for a step that ran no model."""
    model = " · ".join(part for part in (provider, model) if part)
    if not harness and not model:
        return NONE
    return " / ".join(part for part in (harness, model) if part)


@dataclass(frozen=True)
class StepCost:
    stage: str
    attempt: int
    route: str  # `harness / model` (`route`), or `—` for steps that ran no model
    duration_s: float | None  # wall time; None while the step has not ended
    tokens_in: int  # every prompt token; the cache counts are part of it
    tokens_out: int
    cache_read: int
    cache_write: int
    cost: Decimal | None  # None: unknown
    partial: bool = False  # the session was cut short: tokens of the messages received
    turns: int | None = None  # agent steps: model calls over the whole session
    peak_context: int | None = None  # agent steps: the input of the session's largest turn
    unknown_costs: int = 0  # for totals: steps that ran a model and whose cost is None
    name: str | None = None  # the step's name within its stage, such as `lint`; None for totals

    @property
    def label(self) -> str:
        return f"{self.stage}:{self.name}" if self.name else self.stage

    @property
    def fresh_in(self) -> int:
        return max(self.tokens_in - self.cache_read - self.cache_write, 0)

    @property
    def has_usage(self) -> bool:
        """A step that ran a model, or any that reported tokens or a cost: the rows of the usage tables."""
        return self.route != NONE or self.tokens_in > 0 or self.tokens_out > 0 or self.cost is not None

    @property
    def cost_unknown(self) -> bool:
        return self.cost is None and self.route != NONE


def _seconds(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    return max((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 0.0)


def from_api(s: Mapping[str, Any]) -> StepCost:
    """Read a step as the runs API returns it (`StepOut` as JSON)."""
    cost = s.get("cost_usd")
    return StepCost(
        stage=s["stage_id"],
        attempt=s["attempt"],
        route=route(s.get("harness"), s.get("served_model") or s.get("model"), s.get("provider")),
        duration_s=_seconds(s.get("started_at"), s.get("ended_at")),
        tokens_in=int(s.get("tokens_in") or 0),
        tokens_out=int(s.get("tokens_out") or 0),
        cache_read=int(s.get("cache_read_tokens") or 0),
        cache_write=int(s.get("cache_write_tokens") or 0),
        cost=None if cost is None else Decimal(str(cost)),
        partial=bool(s.get("usage_partial")),
        turns=s.get("turns"),
        peak_context=s.get("peak_context_tokens"),
        name=s.get("name"),
    )


def with_usage(steps: Iterable[StepCost]) -> list[StepCost]:
    return [s for s in steps if s.has_usage]


def total(steps: Sequence[StepCost], stage: str = "Total") -> StepCost:
    """Sum the steps: `attempt` is their count, peak context the largest step's, cost the known costs."""
    durations = [s.duration_s for s in steps if s.duration_s is not None]
    return StepCost(
        stage=stage,
        attempt=len(steps),
        route="",
        duration_s=sum(durations, 0.0),
        tokens_in=sum(s.tokens_in for s in steps),
        tokens_out=sum(s.tokens_out for s in steps),
        cache_read=sum(s.cache_read for s in steps),
        cache_write=sum(s.cache_write for s in steps),
        cost=sum((s.cost for s in steps if s.cost is not None), Decimal(0)),
        partial=any(s.partial for s in steps),
        turns=sum(s.turns or 0 for s in steps),
        peak_context=max((s.peak_context or 0 for s in steps), default=0),  # the largest step's, never a sum
        unknown_costs=sum(1 for s in steps if s.cost_unknown),
    )


def by_route(steps: Iterable[StepCost]) -> dict[str, list[StepCost]]:
    """Group the steps that ran a model by `harness / model`, in the order each route first ran."""
    groups: dict[str, list[StepCost]] = {}
    for s in steps:
        if s.route != NONE:
            groups.setdefault(s.route, []).append(s)
    return groups
