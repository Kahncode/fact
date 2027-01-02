"""The periods Insights reads (`docs/spec/ui-insights.md`, Computed once, up to yesterday): whole UTC days, ending yesterday."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import IntEnum


class PeriodDays(IntEnum):
    """How many days a period may hold."""

    WEEK = 7
    MONTH = 30
    QUARTER = 90


def day_start(day: date) -> datetime:
    return datetime.combine(day, time(), tzinfo=UTC)


@dataclass(frozen=True)
class Period:
    """The days from `first` to `last`, both included."""

    first: date
    last: date

    @classmethod
    def until_yesterday(cls, days: int, now: datetime) -> Period:
        """Return the last `days` UTC days that are over at `now`."""
        today = now.astimezone(UTC).date()
        return cls(today - timedelta(days=days), today - timedelta(days=1))

    @property
    def start(self) -> datetime:
        return day_start(self.first)

    @property
    def end(self) -> datetime:
        """When its last day is over: its days hold the moments before it."""
        return day_start(self.last + timedelta(days=1))

    def days(self) -> list[date]:
        return [self.first + timedelta(days=n) for n in range((self.last - self.first).days + 1)]

    def previous(self) -> Period:
        """Return the period of the same length right before."""
        length = self.last - self.first
        last = self.first - timedelta(days=1)
        return Period(last - length, last)
