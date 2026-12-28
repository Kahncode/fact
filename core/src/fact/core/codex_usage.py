"""
A ChatGPT subscription's usage windows, as Codex reports them: each by its limit and its length, never a name.

A plan has some of a five-hour, a weekly and a 30-day window (a free plan the last alone). A limit Codex keeps apart,
such as one model's, has windows of its own, held to the reserve of their length (`fact.core.usage_reserve`).
`fact.harness.codex.usage_windows` reads them from a session's file.
"""

from datetime import datetime
from typing import Literal

from fact.core.model_columns import as_utc
from pydantic import BaseModel, ConfigDict, field_validator

# the length in minutes of the window each field of `codex.reserve` holds
LENGTHS: dict[Literal["five_hour", "weekly", "monthly"], int] = {
    "five_hour": 5 * 60,
    "weekly": 7 * 24 * 60,
    "monthly": 30 * 24 * 60,
}
LENGTH_TOLERANCE = 0.05  # Codex rounds a window's length (299 minutes is the five-hour one)


class CodexWindow(BaseModel):
    """One usage window, `minutes` long; `limit` is the id of the limit it is of, None for the plan's own."""

    model_config = ConfigDict(frozen=True)

    minutes: int
    utilization: float  # 0..1
    resets_at: datetime
    limit: str | None = None

    @field_validator("resets_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        """Take a reset time without an offset as UTC, so windows always compare."""
        return as_utc(value)

    @property
    def reserve_field(self) -> Literal["five_hour", "weekly", "monthly"] | None:
        """The field of `codex.reserve` that holds it, by its length; None for a length fact does not know."""
        near = (f for f, length in LENGTHS.items() if abs(self.minutes - length) <= length * LENGTH_TOLERANCE)
        return next(near, None)

    @property
    def name(self) -> str:
        """`weekly`, or `60m` for a length fact does not know, after the limit's id when it is not the plan's."""
        length = self.reserve_field or f"{self.minutes}m"
        return f"{self.limit} {length}" if self.limit else length


class CodexUsage(BaseModel):
    """A Codex account's usage windows."""

    model_config = ConfigDict(frozen=True)

    windows: tuple[CodexWindow, ...] = ()

    def used_up(self) -> tuple[CodexWindow, ...]:
        return tuple(w for w in self.windows if w.utilization >= 1)

    def merge(self, newer: CodexUsage) -> CodexUsage:
        """Windows by limit and length, the newer one winning; windows only in `self` are kept."""
        by_name = {w.name: w for w in (*self.windows, *newer.windows)}
        return CodexUsage(windows=tuple(by_name.values()))
