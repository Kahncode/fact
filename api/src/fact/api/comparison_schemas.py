"""The bodies of the comparisons' routes (`fact.api.routers.comparisons`)."""

from datetime import datetime
from enum import StrEnum

from fact.api.comparison_results import ArmResult
from fact.core.benchmarks import MAX_REPETITIONS
from fact.core.enums import RunOutcome, RunStatus
from pydantic import BaseModel, Field

MAX_TASKS = 50  # of one comparison
MAX_VARIANTS = 20


class ComparisonAsk(BaseModel):
    """What to compare: variants of an experiment, always beside the default, on benchmark tasks of the project."""

    experiment: str = Field(min_length=1, max_length=100)
    variants: list[str] = Field(default_factory=list, max_length=MAX_VARIANTS)
    tasks: list[str] = Field(default_factory=list, max_length=MAX_TASKS)  # their keys
    # of each variant, and of the default, on each task; None: the project's `benchmarks.repetitions`
    runs_each: int | None = Field(default=None, ge=1, le=MAX_REPETITIONS)


class LeftOutTask(BaseModel):
    key: str
    reason: str


class ComparisonPreview(BaseModel):
    """What starting it would run: `runs` is what is done, what goes already and what is left to start."""

    runs_each: int
    runs: int
    runs_ended: int
    runs_going: int
    runs_left: int
    # what the runs left would cost, from what each task's runs did (one with none: the others' average); None: not known
    estimated_cost_usd: float | None = None
    left_out: list[LeftOutTask] = Field(default_factory=list)  # tasks an earlier run already showed measure nothing


class ComparisonState(StrEnum):
    WAITING = "waiting"  # none of its runs goes: the next waits for its turn
    RUNNING = "running"
    FINISHED = "finished"
    STOPPED = "stopped"
    ENDED_EARLY = "ended_early"


class ComparisonWait(StrEnum):
    """Why a waiting comparison waits."""

    PAUSED = "paused"  # the project is
    READY_TASKS = "ready_tasks"  # ready tasks go first
    BACKGROUND_RUNS = "background_runs"  # another scoring or benchmark run goes


class ComparisonRow(BaseModel):
    """A comparison in the list: what it compares and how far it is."""

    id: int
    experiment: str
    variants: list[str]  # beside the default
    tasks: list[str]  # their keys, those left out included
    runs_each: int
    state: ComparisonState
    runs_ended: int  # of `runs`
    runs: int  # what it asked for, but for the tasks left out
    started_at: datetime
    started_by: str | None = None  # None: not known
    ended_at: datetime | None = None
    stopped_by: str | None = None
    end_reason: str | None = None  # why it ended early


class ComparedTask(BaseModel):
    """A task of a comparison, and its own results; none when it was left out."""

    key: str
    title: str | None = None
    deleted: bool = False  # the benchmark task was deleted since
    left_out: str | None = None  # why it counts in no result
    results: list[ArmResult] = Field(default_factory=list)


class ComparisonOut(ComparisonRow):
    """One comparison with what it measured: each variant's line, then the default's, over every task and per task."""

    waits_for: ComparisonWait | None = None  # None: it does not wait, or nothing fact knows of holds it
    too_few_runs: bool  # too few to conclude
    score_names: list[str] = Field(default_factory=list)  # a scorer's main one (named as it is) first, then by name
    results: list[ArmResult]
    task_results: list[ComparedTask]
    report: None = None  # its agent's report, once one is written


class NotCounted(StrEnum):
    """Why a run of a comparison counts in no result."""

    STOPPED = "stopped"
    TASK_LEFT_OUT = "task_left_out"


class ComparedRun(BaseModel):
    """One run of a comparison."""

    id: str
    task_key: str
    variant: str  # `default` for the default
    status: RunStatus
    outcome: RunOutcome | None = None
    cost_usd: float
    machine_seconds: float
    created_at: datetime
    config_version: str | None = None  # what it ran on; None until its worker says
    fact_version: str | None = None
    before: bool  # it was done, or going, before the comparison started
    not_counted: NotCounted | None = None  # None: it counts


class ComparisonUse(BaseModel):
    """A comparison going now that uses a benchmark task."""

    id: int
    experiment: str
