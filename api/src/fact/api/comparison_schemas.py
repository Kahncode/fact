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


class TaskRunsDone(BaseModel):
    """How many of the runs a comparison takes from a task ended already."""

    key: str
    runs_ended: int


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
    tasks_done: list[TaskRunsDone] = Field(default_factory=list)  # `runs_ended` by task, those left out not listed


class ComparisonState(StrEnum):
    WAITING = "waiting"  # none of its runs goes: the next waits for its turn
    RUNNING = "running"
    FINISHED = "finished"
    STOPPED = "stopped"
    ENDED_EARLY = "ended_early"


class ComparisonWait(StrEnum):
    """Why a waiting comparison waits."""

    PAUSED = "paused"  # the project is
    READY_TASKS = "ready_tasks"  # ready tasks wait too, and most starts go to them
    BACKGROUND_RUNS = "background_runs"  # another scoring or benchmark run goes


class NextStep(StrEnum):
    """What a comparison's report recommends."""

    SHIP = "ship"
    TRY_ON_LIVE_RUNS = "try_on_live_runs"
    RUN_MORE = "run_more"
    DROP = "drop"


class ComparisonVerdict(BaseModel):
    """What a comparison's report concludes, in the list."""

    next_step: NextStep
    summary: str


class RankedVariant(BaseModel):
    variant: str  # `default` for the default
    reason: str


class ComparisonReport(ComparisonVerdict):
    """An agent's report on a comparison: nothing writes one yet."""

    run_id: str  # the analysis run that wrote it
    recorded_at: datetime
    ranking: list[RankedVariant]  # the best first
    report: str  # markdown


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
    verdict: ComparisonVerdict | None = None  # its report's, once one is written


class CountedTaskRun(BaseModel):
    """A run that counts in a task's results."""

    id: str
    variant: str
    status: RunStatus
    outcome: RunOutcome | None = None


class ComparedTask(BaseModel):
    """A task of a comparison, and its own results; none when it was left out."""

    key: str
    title: str | None = None
    copied_from: str | None = None  # the task it copies; None: written by hand
    deleted: bool = False  # the benchmark task was deleted since
    left_out: str | None = None  # why it counts in no result
    results: list[ArmResult] = Field(default_factory=list)
    runs: list[CountedTaskRun] = Field(default_factory=list)  # those its results count, oldest first


class ComparisonOut(ComparisonRow):
    """One comparison with what it measured: each variant's line, then the default's, over every task and per task."""

    waits_for: ComparisonWait | None = None  # None: it does not wait, or nothing fact knows of holds it
    ready_tasks: int = 0  # how many ready tasks wait too, while it waits for them
    more_ready: bool = False  # that count stops at the first few the scheduler would try: there may be more
    ahead: int = 0  # how many older comparisons still go, whose runs start first, while it waits
    declared: bool  # the project still declares its experiment and every variant of it, so it can be compared again
    cost_usd: float  # what its runs that count cost so far
    too_few_runs: bool  # too few to conclude
    score_names: list[str] = Field(default_factory=list)  # a scorer's main one (named as it is) first, then by name
    results: list[ArmResult]
    task_results: list[ComparedTask]
    report: ComparisonReport | None = None  # its agent's report, once one is written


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
    ended_at: datetime | None = None
    config_version: str | None = None  # what it ran on; None until its worker says
    fact_version: str | None = None
    before: bool  # it was done, or going, before the comparison started
    not_counted: NotCounted | None = None  # None: it counts


class ComparisonUse(BaseModel):
    """A comparison going now that uses a benchmark task."""

    id: int
    experiment: str
