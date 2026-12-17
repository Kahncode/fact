"""A project's spend of the day against its daily budget: what counts, when it is reached, and whom its hold holds."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fact.core.budget import day_spend

NOON = datetime(2026, 12, 17, 12, tzinfo=UTC)
MIDNIGHT = datetime(2026, 12, 17, tzinfo=UTC)


def test_only_today_s_known_costs_count_and_an_unknown_one_is_counted_apart() -> None:
    costs = [
        (MIDNIGHT - timedelta(seconds=1), Decimal(50)),  # yesterday's: nothing
        (NOON - timedelta(hours=3), Decimal("4.5")),
        (NOON - timedelta(hours=2), None),  # a session cut short: no cost reported
        (NOON - timedelta(hours=1), Decimal(6)),
        (NOON - timedelta(minutes=30), Decimal(1)),
    ]

    spend = day_spend(costs, 10, NOON)

    assert (spend.spent_usd, spend.unknown_steps) == (Decimal("11.5"), 1)
    assert spend.reached_at == NOON - timedelta(hours=1)  # the step that crossed it, not the one after
    assert spend.held
    assert spend.resets_at == MIDNIGHT + timedelta(days=1)


@pytest.mark.parametrize(
    ("spent", "budget", "held", "warned"),
    [
        (Decimal("7.99"), 10, False, False),
        (Decimal(8), 10, False, True),  # 80%: warned, not held
        (Decimal(10), 10, True, True),  # at the limit: held
        (Decimal(0), 0, True, True),  # a budget of 0 spends nothing: held from 00:00 UTC
        (Decimal(1000), None, False, False),  # no budget: no limit
    ],
)
def test_the_warning_and_the_hold_by_the_share_spent(
    spent: Decimal, budget: float | None, *, held: bool, warned: bool
) -> None:
    spend = day_spend([(NOON - timedelta(hours=1), spent)], budget, NOON)
    assert (spend.held, spend.warned) == (held, warned)


def test_a_lift_holds_for_the_day_it_was_made_alone() -> None:
    costs = [(NOON - timedelta(hours=1), Decimal(20))]

    lifted_today = day_spend(costs, 10, NOON, lifted_at=NOON - timedelta(minutes=5))
    lifted_yesterday = day_spend(costs, 10, NOON, lifted_at=MIDNIGHT - timedelta(minutes=5))

    assert (lifted_today.held, lifted_yesterday.held) == (False, True)


def test_the_hold_spares_a_run_a_person_started_once_the_budget_was_reached() -> None:
    reached = NOON - timedelta(hours=1)
    spend = day_spend([(reached, Decimal(20))], 10, NOON)

    assert spend.holds(by_person=False, created_at=NOON)  # the scheduler's run: held whenever it started
    assert spend.holds(by_person=True, created_at=reached - timedelta(minutes=1))  # a person's, started before
    assert not spend.holds(by_person=True, created_at=reached + timedelta(minutes=1))  # started knowing of it
