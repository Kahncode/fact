"""The usage tables' rows and totals, against the case the UI's mirror (`web/src/lib/usage.ts`) is tested on too."""

import json
from decimal import Decimal
from pathlib import Path

from fact.core.step_usage import StepCost, by_route, from_api, total, with_usage

CASE = json.loads((Path(__file__).parents[2] / "web" / "src" / "test" / "usage-case.json").read_text("utf-8"))


def _sums(t: StepCost) -> dict:
    return {
        "steps": t.attempt,
        "duration_s": t.duration_s,
        "turns": t.turns,
        "peak_context": t.peak_context,
        "uncached_input": t.fresh_in,
        "cache_read": t.cache_read,
        "cache_write": t.cache_write,
        "output": t.tokens_out,
        "cost": t.cost,
        "unknown_costs": t.unknown_costs,
    }


def _expected(sums: dict) -> dict:
    return {key: value for key, value in sums.items() if key != "route"} | {"cost": Decimal(sums["cost"])}


def test_rows_and_totals_match_the_shared_case() -> None:
    rows = with_usage(from_api(s) for s in CASE["steps"])
    expected = CASE["expected"]
    assert [
        {
            "label": s.label,
            "attempt": s.attempt,
            "route": s.route,
            "uncached_input": s.fresh_in,
            "cost": None if s.cost is None else str(s.cost),
            "cost_unknown": s.cost_unknown,
            "partial": s.partial,
        }
        for s in rows
    ] == expected["rows"]
    assert _sums(total(rows)) == _expected(expected["total"])
    routes = by_route(rows)
    assert list(routes) == [r["route"] for r in expected["routes"]]
    assert [_sums(total(group)) for group in routes.values()] == [_expected(r) for r in expected["routes"]]
