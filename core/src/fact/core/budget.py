"""
A project's daily budget (`runner-pools.md`, Budgets): what it spent since 00:00 UTC, and whether that holds it.

What counts is the cost its runs' steps reported, by the day their step ended, dry, scoring and benchmark runs
included. A step whose cost is unknown (NULL, `docs/adr/2026-11-27-unknown-cost-is-null.md`) adds nothing and is
counted apart. It is read from state on each read and never stored (`fact.api.budgets`): at `WARN_SHARE` of the budget
the project's Inbox gets one warning a day, at the budget the project is held until the next 00:00 UTC (`DaySpend.held`)
by the same rule as a paused pool (`fact.core.pool_pause.PoolPause.holds`), unless an admin lifted it for today.
"""

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, computed_field

WARN_SHARE = Decimal("0.8")  # the share of the budget at which the project's admins are warned, once a day


def day_start(at: datetime) -> datetime:
    """Return 00:00 UTC of the day `at` falls in: what a day's spend counts from."""
    return datetime.combine(at.astimezone(UTC).date(), time(), tzinfo=UTC)


def next_day(at: datetime) -> datetime:
    """Return the next 00:00 UTC after `at`: when a budget's hold ends."""
    return day_start(at) + timedelta(days=1)


class DaySpend(BaseModel):
    """A project's spend of the day against its budget, as the scheduler, the banner and Settings read it."""

    model_config = ConfigDict(frozen=True)

    day: date  # the UTC day counted
    budget_usd: Decimal | None  # `budget_usd_per_day`; None: no limit
    spent_usd: Decimal  # the known costs its steps reported today
    unknown_steps: int  # its agent steps that ended today with no reported cost: they count nothing
    # when the known spend reached the budget: the end of the step that crossed it; None while it has not
    reached_at: datetime | None = None
    lifted: bool = False  # an admin lifted the hold for the rest of the day (`projects.budget_lifted_at`)
    resets_at: datetime  # the next 00:00 UTC

    @computed_field  # type: ignore[prop-decorator]
    @property
    def held(self) -> bool:
        """Whether the budget holds the project now: reached today, and not lifted."""
        return self.reached_at is not None and not self.lifted

    @property
    def warned(self) -> bool:
        """Whether today's spend reached `WARN_SHARE` of the budget."""
        return self.budget_usd is not None and self.spent_usd >= self.budget_usd * WARN_SHARE

    def holds(self, *, by_person: bool, created_at: datetime) -> bool:
        """Whether the hold holds a run going on: every run but one a person started once the budget was reached."""
        if not self.held:
            return False
        if not by_person:
            return True
        started = created_at if created_at.tzinfo else created_at.replace(tzinfo=UTC)
        return self.reached_at is not None and started < self.reached_at

    def detail(self, project: str) -> str:
        """`project fact reached its daily budget of $20.00 ($20.41 spent today): held until 2026-12-18 00:00 UTC`."""
        return (
            f"project {project} reached its daily budget of ${self.budget_usd:.2f} (${self.spent_usd:.2f} spent today):"
            f" held until {self.resets_at:%Y-%m-%d %H:%M} UTC"
        )


def day_spend(
    costs: Iterable[tuple[datetime, Decimal | None]],
    budget_usd: float | Decimal | None,
    at: datetime,
    *,
    lifted_at: datetime | None = None,
) -> DaySpend:
    """
    Sum the day's `costs` (each step's end and reported cost, None: unknown) against the budget, as of `at`.

    Steps that ended before 00:00 UTC of `at`'s day count nothing; a lift made since then lifts the hold.
    """
    start = day_start(at)
    budget = None if budget_usd is None else Decimal(str(budget_usd))
    spent, unknown = Decimal(0), 0
    reached = start if budget == 0 else None  # a budget of 0 spends nothing: held all day
    for ended, cost in sorted(((_aware(e), c) for e, c in costs), key=lambda found: found[0]):
        if ended < start:
            continue
        if cost is None:
            unknown += 1
            continue
        spent += cost
        if reached is None and budget is not None and spent >= budget:
            reached = ended
    lifted = lifted_at is not None and _aware(lifted_at) >= start
    return DaySpend(
        day=start.date(),
        budget_usd=budget,
        spent_usd=spent,
        unknown_steps=unknown,
        reached_at=reached,
        lifted=lifted,
        resets_at=next_day(at),
    )


def _aware(at: datetime) -> datetime:
    """SQLite returns naive datetimes: they are UTC."""
    return at if at.tzinfo else at.replace(tzinfo=UTC)
