"""Summaries of a series of values: average, p95, max and a distribution over fixed buckets."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

# Bucket upper bounds (inclusive); the last bucket takes everything above.
LENGTH_BUCKETS = (10, 25, 50, 100)
COMPLEXITY_BUCKETS = (5, 10, 20, 50)
FILE_BUCKETS = (50, 100, 200, 300, 500)  # code lines of a file


def percentile(values: Sequence[float], share: float) -> float:
    """The nearest-rank percentile: the smallest value with at least `share` of the values at or below it."""
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def distribution(values: Sequence[float], bounds: Sequence[int]) -> dict[str, int]:
    labels = [f"{low + 1}-{high}" for low, high in zip((0, *bounds[:-1]), bounds, strict=True)]
    labels.append(f">{bounds[-1]}")
    counts = dict.fromkeys(labels, 0)
    for value in values:
        index = next((i for i, bound in enumerate(bounds) if value <= bound), len(bounds))
        counts[labels[index]] += 1
    return counts


def summary(values: Sequence[float], bounds: Sequence[int]) -> dict[str, Any]:
    return {
        "avg": round(sum(values) / len(values), 2) if values else 0,
        "p95": percentile(values, 0.95),
        "max": max(values, default=0),
        "distribution": distribution(values, bounds),
    }
