"""The bodies of the comparisons' routes (`fact.api.routers.comparisons`)."""

from datetime import datetime
from enum import StrEnum

from fact.core.benchmarks import MAX_REPETITIONS
from fact.core.comparison_data import ArmResult, ComparisonReport, NextStep
from fact.core.enums import RunOutcome, RunStatus
from fact.core.setups import NamedSetup, Setup
from pydantic import BaseModel, Field

MAX_TASKS = 50  # of one comparison
MAX_SETUPS = 20


class ComparisonAsk(BaseModel):
    """What to compare: setups, each a variant of the experiment or the default on a pool, on benchmark tasks."""

    experiment: str | None = Field(default=None, min_length=1, max_length=100)  # None: every setup is the default
    setups: list[Setup] = Field(default_factory=list, max_length=MAX_SETUPS)
    # which of `setups`, from 0, the others are compared with; None: the default's first, else the first
    reference: int | None = Field(default=None, ge=0)
    tasks: list[str] = Field(default_factory=list, max_length=MAX_TASKS)  # their keys
    # of each setup on each task; None: the project's `benchmarks.repetitions`
    runs_each: int | None = Field(default=None, ge=1, le=MAX_REPETITIONS)


class PreviewAsk(BaseModel):
    """`ComparisonAsk` as a query says it: a setup is its variant and its pool's key, `<variant>@<project>/<pool>`."""

    experiment: str | None = Field(default=None, min_length=1, max_length=100)
    setups: list[str] = Field(default_factory=list, max_length=MAX_SETUPS)
    tasks: list[str] = Field(default_factory=list, max_length=MAX_TASKS)
    runs_each: int | None = Field(default=None, ge=1, le=MAX_REPETITIONS)

    def ask(self) -> ComparisonAsk:
        setups = [each.rpartition("@") for each in self.setups]  # no pool's key holds one
        return ComparisonAsk(
            experiment=self.experiment,
            setups=[Setup.model_construct(variant=variant, pool=pool) for variant, _, pool in setups],
            tasks=self.tasks,
            runs_each=self.runs_each,
        )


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
    POOL_PAUSED = "pool_paused"  # the pool its next runs keep to is paused
    NO_RUNNER = "no_runner"  # no runner is connected to that pool


class ComparisonVerdict(BaseModel):
    """What a comparison's latest report concludes, in the list."""

    next_step: NextStep | None = None  # None: only pools were compared, with enough runs
    summary: str  # one line


class ComparisonReportOut(ComparisonReport):
    """A comparison's latest report, whole."""

    run_id: str  # the analysis run that wrote it
    recorded_at: datetime


class ComparisonRow(BaseModel):
    """A comparison in the list: what it compares and how far it is."""

    id: int
    experiment: str | None  # None: it compares runner pools alone
    setups: list[NamedSetup]  # each with its name here, which its results and runs go by
    reference: str  # the name of the setup the others are compared with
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
    verdict: ComparisonVerdict | None = None  # its latest report's, once one is written


class CountedTaskRun(BaseModel):
    """A run that counts in a task's results."""

    id: str
    setup: str  # its name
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


class SetupMachine(BaseModel):
    setup: str  # its name
    machine: str


class ComparisonOut(ComparisonRow):
    """One comparison with what it measured: each setup's line, over every task and per task."""

    waits_for: ComparisonWait | None = None  # None: it does not wait, or nothing fact knows of holds it
    waits_for_pool: str | None = None  # the key of the pool that holds it, for `pool_paused` and `no_runner`
    ready_tasks: int = 0  # how many ready tasks wait too, while it waits for them
    more_ready: bool = False  # that count stops at the first few the scheduler would try: there may be more
    ahead: int = 0  # how many older comparisons still go, whose runs start first, while it waits
    declared: bool  # the project still declares its experiment, variants and pools, so it can be compared again
    cost_usd: float  # what its runs that count cost so far
    too_few_runs: bool  # too few to conclude
    # the machine most runs of each setup were on, for the setups of one pool where that differs: their machine times
    # may show the machines; empty: none does
    machines: list[SetupMachine] = Field(default_factory=list)
    score_names: list[str] = Field(default_factory=list)  # a scorer's main one (named as it is) first, then by name
    results: list[ArmResult]
    task_results: list[ComparedTask]
    report: ComparisonReportOut | None = None  # the latest its agent wrote; None: none yet
    # a report asked for waits for these runs to end and be scored, then is written by itself; None: none waits
    runs_left_to_score: int | None = None
    analysis_run_id: str | None = None  # the analysis run going now, which writes the next report


class NotCounted(StrEnum):
    """Why a run of a comparison counts in no result."""

    STOPPED = "stopped"
    TASK_LEFT_OUT = "task_left_out"


class ComparedRun(BaseModel):
    """One run of a comparison."""

    id: str
    task_key: str
    setup: str  # its name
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
    experiment: str | None  # None: it compares runner pools alone
