"""Request and response models for runs, their outputs and steps."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from fact.api.run_predicates import Merge
from fact.api.stored_outcomes import StoredStepOutcome
from fact.core.chat_questions import ChatQuestionOption
from fact.core.conversation import StepInstruction
from fact.core.enums import (
    ChangeSetState,
    HumanNeed,
    NotificationType,
    OutputType,
    RunOutcome,
    RunStatus,
    RunTrigger,
    StagePlace,
    StartedBy,
    StepExecutor,
    StepOutcome,
    StepStatus,
)
from fact.core.pool_pause import RunHold
from fact.core.run_end import RunEnd
from pydantic import BaseModel, ConfigDict, Field


class ManifestStage(BaseModel):
    """
    One stage of the workflow's manifest: a node of the run's graph; `loops_to` is where a failure loops back.

    `place` says where it stands in the graph. A stage on an alternative path `leaves_from` a stage of the main path and
    `returns_to` one; no `returns_to` means it goes further back, to its `loops_to`, or returns nowhere.
    """

    id: str
    label: str
    executor: StepExecutor
    loops_to: str | None = None
    place: StagePlace = StagePlace.MAIN_PATH
    leaves_from: str | None = None
    returns_to: str | None = None


class RunCreate(BaseModel):
    workflow_id: str
    project: str
    task_key: str
    workflow_type: str
    complexity: str | None = None
    worker_version: str | None = None
    home_sha: str | None = None
    trigger: RunTrigger = RunTrigger.MANUAL
    started_by: StartedBy = StartedBy.PERSON


class RunUpdate(BaseModel):
    status: RunStatus | None = None
    outcome: RunOutcome | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    human_touches: int | None = Field(default=None, ge=0)
    worker_version: str | None = Field(default=None, max_length=64)
    home_sha: str | None = Field(default=None, max_length=64)
    fact_version: str | None = Field(default=None, max_length=32)
    config_version: str | None = Field(default=None, max_length=64)
    manifest: list[ManifestStage] | None = None  # the workflow's stages, recorded once at its start
    end: RunEnd | None = None  # which stage ended a `needs_human` run and how, recorded with its end


class StepCreate(BaseModel):
    stage_id: str
    name: str | None = Field(default=None, max_length=100)
    executor: StepExecutor
    attempt: int = Field(default=1, ge=1)
    queued_at: datetime | None = None
    started_at: datetime | None = None
    harness: str | None = None
    model: str | None = None
    # the machine it runs on, a runner's or a job's: with it the step records its run's pool; None: on none, such as a gate
    machine_id: str | None = Field(default=None, max_length=200)


class StepUpdate(BaseModel):
    status: StepStatus | None = None
    outcome: StepOutcome | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    wait_seconds: float | None = Field(default=None, ge=0)
    tokens_in: int | None = Field(default=None, ge=0)
    tokens_out: int | None = Field(default=None, ge=0)
    cache_read_tokens: int | None = Field(default=None, ge=0)
    cache_write_tokens: int | None = Field(default=None, ge=0)
    cost_usd: Decimal | None = Field(default=None, ge=0)  # an explicit null records a cost the harness never reported
    usage_partial: bool | None = None
    turns: int | None = Field(default=None, ge=0)  # agent steps: model calls over the whole session
    peak_context_tokens: int | None = Field(default=None, ge=0)  # agent steps: the input of the largest turn
    # agent steps: what ran behind `harness` and `model`, as the harness reported it
    harness_version: str | None = Field(default=None, max_length=100)
    served_model: str | None = Field(default=None, max_length=100)
    log_ref: str | None = None
    transcript_ref: str | None = None
    changes_ref: str | None = None  # a writing step's `changes.json`: what its commits changed, with the diffs
    inputs: dict[str, Any] | None = None  # what the attempt received, recorded at its start
    # an agent step's: every instruction its session received, oldest first; the list replaces the row's
    instructions: list[StepInstruction] | None = None
    outputs: dict[str, Any] | None = None


class StepOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    stage_id: str
    name: str | None
    executor: StepExecutor
    attempt: int
    status: StepStatus
    outcome: StoredStepOutcome | None
    harness: str | None
    model: str | None
    harness_version: str | None = None  # agent steps: the harness CLI's version, when it reported one
    served_model: str | None = None  # agent steps: the model the provider served, when the harness reported it
    queued_at: datetime | None
    started_at: datetime | None
    ended_at: datetime | None
    wait_seconds: float
    tokens_in: int
    tokens_out: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal | None
    usage_partial: bool
    turns: int | None
    peak_context_tokens: int | None
    log_ref: str | None
    transcript_ref: str | None
    changes_ref: str | None  # a writing step's `changes.json` (files, lines and diffs); None: it changed nothing
    inputs: dict[str, Any] | None  # what the attempt received; None for steps recorded before inputs were
    # an agent step's: every instruction a person gave that its session received, oldest first; None when none
    instructions: list[StepInstruction] | None = None
    outputs: dict[str, Any] | None


class OutputIn(BaseModel):
    """What a run produced, as its step records it (`fact.core.types.RunOutput`); the key is in the path."""

    output_type: OutputType
    state: str | None = Field(default=None, max_length=20)
    pushed: bool = True
    url: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class OutputOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    output_type: OutputType
    # each output type's own words, a project's script's included: a change set's `ChangeSetState`, a proposal's `discarded`
    state: str | None
    pushed: bool
    url: str | None
    data: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class ScoreIn(BaseModel):
    """A score about the run in the path (the spec's `experiments.md`, Measures): a named number."""

    name: str = Field(min_length=1, max_length=100)
    value: float = Field(allow_inf_nan=False)
    scorer: str | None = Field(default=None, max_length=100)
    scorer_version: str | None = Field(default=None, max_length=64)  # the config version of its scorer's `.fact/`
    scoring_run_id: str | None = Field(default=None, max_length=32)  # the run that wrote it
    note: str | None = Field(default=None, max_length=4000)  # a judge's reason


class ScoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    value: float
    scorer: str | None
    scorer_version: str | None
    scoring_run_id: str | None
    note: str | None
    recorded_at: datetime


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workflow_id: str
    project_id: int
    task_key: str
    workflow_type: str
    status: RunStatus
    outcome: RunOutcome | None
    complexity: str | None
    trigger: RunTrigger
    started_by: StartedBy
    worker_version: str | None
    home_sha: str | None
    fact_version: str | None  # the fact version of the worker that ran it
    config_version: str | None  # the git tree hash of `.fact/` it loaded: with the fact version, the run's version
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    machine_seconds: float
    human_wait_seconds: float
    tokens_in: int
    tokens_out: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal
    cost_unknown_steps: int
    human_touches: int
    # when fact deleted its files (logs, transcripts, diffs), 30 days after it ended; None: they are still there
    files_deleted_at: datetime | None = None
    outputs: list[OutputOut] = Field(default_factory=list)  # what the run produced, as its steps recorded it


class CurrentStage(BaseModel):
    """Where an active run is: the stage of its latest step not finished, else of its latest step."""

    id: str
    label: str  # the manifest's label, else the stage id
    status: StepStatus  # the step's


class RunPR(BaseModel):
    """One PR of the run's change set, with the change set's state and, once it merged, how it merged."""

    repo: str
    number: int
    url: str
    state: ChangeSetState | None  # the change set's; None when its output recorded none, or no state of a change set
    # how the change set merged (`MergeReview`: `auto_merged` or `human_review`, from its output); None unless merged
    merge_review: Merge | None


class RunRow(RunOut):
    """A row of the runs list: the run plus what the Runs page shows of it."""

    task_title: str | None = None  # from the task mirror; None before its task is mirrored
    task_url: str | None = None  # the task's page in its tracker; None for an internal task
    current_stage: CurrentStage | None = None  # None for a finished run, or one with no step yet
    prs: list[RunPR] = Field(default_factory=list)
    # what holds the run while it waits for a slot: its pool's pause, until when (`fact.api.run_holds`); None: nothing
    pool_hold: RunHold | None = None


class TaskNeeds(BaseModel):
    """
    What a task or run needs from a person: its newest open inbox item asking for something.

    Every notification type but the informational ones. The UI's Needs you card renders it the same on the task's page, the run's
    page, the step's panel and in the inbox.
    """

    notification_id: int  # the inbox item it is
    run_id: str | None
    notification_type: NotificationType  # never an informational one
    title: str
    body: str
    task_key: str | None = None
    link: str | None = None  # what to open, such as an `error`'s file to fix
    gate_id: str | None = None  # a `gate_waiting`'s gate, answered in place
    held_reason: str | None = None  # a `task_held`'s: why its task is held
    review_reasons: list[str] | None = None  # a `prs_ready`'s: why its PRs need a review
    # what it needs from a person: an action (Done) or an instruction (an answer, a reschedule); None for neither, such
    # as a gate asking no need (`fact.api.human_needs`)
    human_need: HumanNeed | None = None
    approve_label: str | None = None  # a gate's own names for its two buttons, where its workflow gave them
    decline_label: str | None = None
    options: list[ChatQuestionOption] | None = None  # the answers a gate's question offers; None when it is open


class RunDetail(RunOut):
    """The run page's run: its row plus its manifest, every step attempt in order, and what links it elsewhere."""

    # the stages the workflow expected at the run's start, in graph order; None for a run that has not started
    manifest: list[ManifestStage] | None = None
    # which stage ended a `needs_human` run and how (its last attempt, its limit, the cause); None when no loop said
    end: RunEnd | None = None
    steps: list[StepOut]
    task_title: str | None = None  # from the task mirror; None before its task is mirrored
    task_url: str | None = None  # the task's page in its tracker; None for an internal task
    temporal_url: str = ""  # the workflow in Temporal's Web UI, for a factory admin alone; else ""
    prs: list[RunPR] = Field(default_factory=list)
    handoff_ref: str | None = None  # the artifact key of the handoff note the run left at its end, once written
    needs: TaskNeeds | None = None  # what the run needs from a person; None when nothing asks
    pool_hold: RunHold | None = None  # what holds the run while it waits for a slot, as on its row
    can_benchmark: bool = False  # it ended and its task can be added to the benchmarks
