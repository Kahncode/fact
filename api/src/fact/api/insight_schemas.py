"""Response models of the Insights API: a project's numbers and one workflow's (`fact.api.insights`)."""

from datetime import date, datetime
from decimal import Decimal

from fact.api.run_schemas import ManifestStage
from pydantic import BaseModel, Field


class DayRuns(BaseModel):
    """The runs created on one UTC day, by how they ended."""

    day: date
    auto_merged: int = 0  # the change set merged with `fact:auto-merge`
    human_review: int = 0  # the change set merged with `fact:needs-review`
    failed: int = 0  # outcome `failed` or `needs_human`
    other: int = 0  # anything else, runs still going included


class DayMerges(BaseModel):
    """The change sets merged on one UTC day, by whether a person acted on their run before the merge."""

    day: date
    no_person: int = 0  # no gate answered, no instruction or stop, no wait for a review
    needed_person: int = 0


class TokenTotals(BaseModel):
    """
    Tokens a harness reported, in the four parts billed at different rates (`fact.core.step_usage`).

    Uncached input is the prompt tokens neither read from nor written to the cache; cache read counts the cached
    prompt again on every turn; cache write is new input the harness cached; output is what the model wrote.
    """

    uncached_input: int = 0
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0


class ModelUsage(BaseModel):
    """The finished steps of one harness and served model over the window's runs."""

    harness: str | None
    model: str | None  # the served one, else the one asked for; None when neither is known
    steps: int
    tokens: TokenTotals
    cost_usd: Decimal  # known costs only
    cost_unknown_steps: int  # steps that reported no cost


class DayCost(BaseModel):
    """The cost reported by the steps that ended on one UTC day, whenever their run was created."""

    day: date
    cost_usd: Decimal = Decimal(0)  # known costs only
    cost_unknown_steps: int = 0  # steps that ran an agent and reported no cost: unknown, never 0
    runs: int = 0  # distinct runs with a step counted above (a known or an unknown cost)


class DayActions(BaseModel):
    """The notifications asking a person to act (`fact.api.insight_days.HUMAN_ACTION_NOTIFICATION_TYPES`) over one UTC day."""

    day: date
    opened: int = 0  # created that day
    resolved: int = 0  # resolved that day, whenever created
    outstanding: int = 0  # still open at the end of the day (at `to` for the window's last day)


class AttemptRuns(BaseModel):
    """The runs that ran a stage once, twice, three times, and four times or more."""

    once: int = 0
    twice: int = 0
    three_times: int = 0
    four_or_more: int = 0


class Spread(BaseModel):
    """The median of some values and the 25th and 75th percentiles around it (linear interpolation)."""

    median: float
    p25: float
    p75: float


class StageDay(BaseModel):
    """A stage's time and cost per run (every attempt added) over the runs that ended on one UTC day and reached it."""

    day: date
    runs: int  # the runs that ended that day and reached the stage
    seconds: Spread | None  # None on a day without a run that reached the stage
    cost_usd: Spread | None  # over the runs whose steps of the stage all reported a cost; None without one
    cost_unknown_runs: int  # runs with a step of the stage that reported no cost: unknown, never 0


class StageInsight(BaseModel):
    """How one stage behaved over the window's runs; cost and time count finished steps only."""

    stage_id: str
    label: str
    runs: int  # runs with at least one step of it
    attempts: int  # its step rows, every attempt
    retries: int  # attempts after the first
    cost_usd: Decimal  # known costs only
    cost_unknown_steps: int  # agent steps that reported no cost
    cost_per_run_usd: Decimal
    machine_seconds: float
    machine_seconds_per_run: float
    failed_runs: int  # failed runs whose failure was at this stage
    tokens: TokenTotals  # finished steps only
    attempt_runs: AttemptRuns  # its runs by how many attempts they made of it
    # workflow insights only (empty or None on the project's):
    first_version: int | None = None  # the first workflow version whose manifest has it, over the whole history
    days: list[StageDay] = []  # every UTC day of the window, by the day each run ended, whatever `version`
    previous_machine_seconds_per_run: float | None = None  # over the previous window, or the previous version's runs
    previous_cost_per_run_usd: Decimal | None = None  # the same


class InsightsWindow(BaseModel):
    """The runs created in [`from_`, `to`) (`from` in JSON)."""

    from_: datetime = Field(serialization_alias="from")
    to: datetime


class Insights(InsightsWindow):
    """The numbers of every project's runs together (Home at `/`)."""

    runs: int
    days: list[DayRuns]
    merged_days: list[DayMerges]  # change sets by the day they merged, whenever their run was created
    cost_days: list[DayCost]  # cost by the day each step ended, whenever its run was created
    action_days: list[DayActions]  # human actions opened, resolved and outstanding per day
    tasks_done: int  # tasks with a run that succeeded and whose change set, if any, merged
    cost_usd: Decimal  # known costs only
    cost_unknown_steps: int
    cost_per_task_usd: Decimal | None  # total cost over tasks done; None when none is done
    needed_person_share: float | None  # finished runs a person touched or reviewed; None without finished runs
    auto_merged_share: float | None  # merged change sets merged by fact; None without a merged change set
    stages: list[StageInsight]
    tokens: TokenTotals  # the finished steps' tokens
    models: list[ModelUsage]  # per harness and served model, the most known cost first


class ProjectInsights(Insights):
    project: str


class Figures(BaseModel):
    """
    A workflow's headline numbers over a set of runs.

    Shares and medians are None without a run to count them over. Total time is `ended_at - started_at` of the runs
    that ended; machine time and cost count finished runs, and the average cost only those whose every agent step
    reported a cost (an unknown cost is never 0).
    """

    runs: int
    success_rate: float | None  # `succeeded` or `nothing_to_do` over finished
    median_total_seconds: float | None
    median_machine_seconds: float | None
    cost_per_run_usd: Decimal | None  # over the finished runs of known cost
    cost_unknown_runs: int  # finished runs with a step that reported no cost
    attempts_per_stage: float | None  # attempts of each stage a run reached, averaged over those run-stage pairs


class Headline(Figures):
    """The headline numbers and the same over the previous window, or over the previous version's runs."""

    previous: Figures | None  # None with `version` 1: no version before it


class VersionStage(BaseModel):
    id: str
    label: str


class VersionInsight(BaseModel):
    """
    One workflow version: the shape of its stage manifest (ids, executors and `loops_to`, labels aside).

    Its first and last run are over all its runs; the numbers over its runs in the window.
    """

    number: int  # v1, v2, ...: in the order of each version's first run over the workflow's whole history
    current: bool  # the newest version
    first_run_at: datetime
    last_run_at: datetime
    added: list[VersionStage]  # stages it has and the version before it had not
    removed: list[VersionStage]  # stages the version before it had and it has not
    runs: int
    success_rate: float | None
    median_total_seconds: float | None
    attempts_per_stage: float | None


class TimeDay(BaseModel):
    """The runs that ended on one UTC day: their total time, machine time, time waiting for a person and cost."""

    day: date
    runs: int
    total_seconds: Spread | None  # None on a day without a run
    machine_seconds: Spread | None
    waiting_seconds: Spread | None
    cost_usd: Spread | None  # the finished runs whose every agent step reported a cost; None without one
    cost_unknown_runs: int  # finished runs with a step that reported no cost: unknown, never 0
    cost_runs: int  # the finished runs of known cost `cost_usd` spreads (not `runs - cost_unknown_runs`)


class StageMove(BaseModel):
    """A move a run made from one stage to another."""

    source: str
    target: str


class EdgeRuns(StageMove):
    """How many runs went this way when they first moved on from `source`."""

    runs: int


class WorkflowInsights(InsightsWindow):
    """One workflow's numbers; with `version`, `headline`, `stages` and `manifest` count only that version's runs."""

    project: str
    workflow_type: str
    runs: int
    days: list[DayRuns]
    merged_days: list[DayMerges]
    stages: list[StageInsight]  # filtered by `version`, but each stage's `days`
    tokens: TokenTotals
    models: list[ModelUsage]
    headline: Headline  # filtered by `version`
    time_days: list[TimeDay]  # every UTC day of the window, by the day each run ended, whatever `version`
    versions: list[VersionInsight]  # the versions with a run in the window, newest first
    # of the newest run of the workflow that recorded one, in or out of the window (of `version`'s newest run)
    manifest: list[ManifestStage] | None
    # the graph's version: `version`, else the newest run's. Its runs in the window, which `edges` count, and every move
    # any run of it ever made
    version_runs: int
    edges: list[EdgeRuns]
    moves: list[StageMove]
