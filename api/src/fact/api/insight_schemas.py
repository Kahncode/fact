"""Response models of the Insights API: a project's numbers and one workflow's (`fact.api.insights`)."""

from datetime import date, datetime
from decimal import Decimal

from fact.api.run_schemas import ManifestStage
from pydantic import BaseModel, Field


class DayRuns(BaseModel):
    """The runs created on one UTC day, by how they ended."""

    day: date
    merged_by_fact: int = 0  # the change set merged with `fact:auto-merge`
    merged_after_review: int = 0  # the change set merged after a person reviewed it
    failed: int = 0  # outcome `failed` or `needs_human`
    other: int = 0  # anything else, runs still going included


class DayMerges(BaseModel):
    """The PRs merged on one UTC day, by whether a person acted on their run before the merge."""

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
    """The finished steps of one harness and model over the window's runs."""

    harness: str | None
    model: str | None
    steps: int
    tokens: TokenTotals
    cost_usd: Decimal  # known costs only
    cost_unknown_steps: int  # steps that reported no cost


class DayCost(BaseModel):
    """The cost reported by the steps that ended on one UTC day, whenever their run was created."""

    day: date
    cost_usd: Decimal = Decimal(0)  # known costs only
    cost_unknown_steps: int = 0  # steps that ran an agent and reported no cost: unknown, never 0


class DayActions(BaseModel):
    """The notifications asking a person to act (`fact.api.insight_days.HUMAN_ACTION_KINDS`) over one UTC day."""

    day: date
    opened: int = 0  # created that day
    resolved: int = 0  # resolved that day, whenever created
    outstanding: int = 0  # still open at the end of the day (at `to` for the window's last day)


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


class InsightsWindow(BaseModel):
    """The runs created in [`from_`, `to`) (`from` in JSON)."""

    from_: datetime = Field(serialization_alias="from")
    to: datetime


class Insights(InsightsWindow):
    """The numbers of every project's runs together (Home at `/`)."""

    runs: int
    days: list[DayRuns]
    merged_days: list[DayMerges]  # PRs by the day they merged, whenever their run was created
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
    models: list[ModelUsage]  # per harness and model, the most known cost first


class ProjectInsights(Insights):
    project: str


class BuildInsight(BaseModel):
    """
    One build (`worker_version`) that ran the workflow; None for runs that recorded none.

    Its versions are those its newest run recorded (`record_run_started`): the fact version, the config version (the
    home's `.fact/` tree hash) and the home commit, which can differ between runs of one build.
    """

    worker_version: str | None
    fact_version: str | None = None
    config_version: str | None = None
    home_sha: str | None = None
    runs: int
    finished: int
    succeeded: int  # outcome `succeeded` or `nothing_to_do`
    success_rate: float | None  # succeeded over finished; None while none finished


class WorkflowInsights(InsightsWindow):
    project: str
    workflow_type: str
    runs: int
    days: list[DayRuns]
    merged_days: list[DayMerges]
    stages: list[StageInsight]
    tokens: TokenTotals
    models: list[ModelUsage]
    builds: list[BuildInsight]  # most runs first
    manifest: list[ManifestStage] | None  # of the newest run of the workflow that recorded one, in or out of the window
