"""
What a day summary holds (`fact.core.day_summary_models.DaySummary`): `DaySums` its `sums`, `RunValues` its `run_values`.

`fact.api.day_compute` makes them from a day's runs, and the Insights numbers add them up.

`DEFINITIONS` moves by one with any change to what these hold or count: a stored summary of another version is then
computed again when it is next read.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import NamedTuple

from fact.api.insight_schemas import AttemptRuns, EdgeRuns, ModelUsage, TokenTotals
from pydantic import BaseModel

DEFINITIONS = 1


class StageSums(BaseModel):
    """One stage's steps in the day's runs; cost, time and tokens of the finished ones."""

    stage_id: str
    runs: int  # runs with at least one step of it
    attempts: int  # its step rows
    retries: int  # attempts after the first
    cost_usd: Decimal  # known costs only
    cost_unknown_steps: int
    machine_seconds: float
    failed_runs: int  # failed runs whose failure was at this stage
    tokens: TokenTotals
    attempt_runs: AttemptRuns


class StageName(NamedTuple):
    stage_id: str
    label: str | None


class DaySums(BaseModel):
    """The counts and sums of the runs created on one day, of one workflow and version."""

    newest_run_at: datetime
    stage_names: list[StageName]  # the newest run's recorded stages, in order: how stages are ordered and labelled
    runs: int
    finished: int
    succeeded: int  # finished `succeeded` or `nothing_to_do`
    needed_person: int
    auto_merged: int  # by `Bucket`, as the three below
    human_review: int
    failed: int
    other: int
    merged_no_person: int  # runs whose change set merged, by whether a person acted before
    merged_needed_person: int
    done_tasks: list[str]  # the keys of the tasks a run did, as two runs of a period can do one task
    cost_usd: Decimal  # every run's known costs
    cost_unknown_steps: int
    costed_runs: int  # runs with a finished step that has a cost or ran a model
    known_cost_usd: Decimal  # of the finished runs whose every cost is known
    known_cost_runs: int
    stages: list[StageSums]
    models: list[ModelUsage]
    edges: list[EdgeRuns]  # each run's first move out of each stage


class RunValue(NamedTuple):
    """One finished run."""

    total_seconds: float | None  # start to end; None for one that never started
    machine_seconds: float
    waiting_seconds: float
    cost_usd: float | None  # None when a step that ran a model reported none


class StageValue(NamedTuple):
    """One stage in one finished run that reached it, every attempt added."""

    seconds: float
    cost_usd: float | None  # None when one of its steps ran a model and reported none


class RunValues(BaseModel):
    """What medians and percentiles are taken over."""

    runs: list[RunValue]
    stages: dict[str, list[StageValue]]


@dataclass(frozen=True)
class Summary:
    """A stored day summary, as read for the numbers that need only sums."""

    day: date
    shape: str  # its runs' `manifest_shape`; "" for none
    sums: DaySums


@dataclass(frozen=True)
class ValuedSummary(Summary):
    values: RunValues


def newest_first[S: Summary](summaries: Iterable[S]) -> list[S]:
    return sorted(summaries, key=lambda s: s.sums.newest_run_at, reverse=True)
