"""
The inputs of the activities recording a run: its start, end, outputs, slot, gates, notifications, handoff and status.

With the results of a run's checks and acceptance criteria, for the PR description. Small, frozen and
JSON-serializable, like the step, git, plan, change set and review inputs (`fact.core.*_inputs`). The
activities are named in `fact.core.activity_contract`; how each one runs is declared in `fact.core.activity_specs`.
"""

from datetime import datetime
from typing import Any, Literal

from fact.core.enums import (
    NotificationSeverity,
    NotificationType,
    RunOutcome,
    StagePlace,
    StepExecutor,
    StepOutcome,
)
from fact.core.gates import GateDecision
from fact.core.notices import NotificationChat, NotificationIcon
from fact.core.run_end import RunEnd
from fact.core.types import (
    PRRef,
    RunOutput,
    Task,
)
from pydantic import BaseModel, ConfigDict, Field

# a change in a run that the task's source hears of through `report_status` (`fact.core.tasks.events`)
TaskEvent = Literal[
    "run_started",
    "gate_opened",
    "gate_answered",
    "failed_asking",
    "prs_opened",
    "merged",
    "completed",
    "closed",
    "stopped",
    "needs_human",
    "pr_opened",
    "nothing_to_do",
]


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True)


class CheckResult(_Input):
    """One check the run passed or failed, such as `lint` or `test`, for the PR description."""

    name: str
    outcome: StepOutcome
    summary: str = ""


class CriterionResult(_Input):
    """One acceptance criterion as the review session judged it, with its evidence, for the PR description."""

    text: str
    met: bool
    evidence: str = ""


class ManifestEntry(_Input):
    """One stage of a workflow's manifest (`fact.sdk.stages.ManifestStage`), as the run records it."""

    id: str
    label: str
    executor: StepExecutor
    loops_to: str | None = None  # the stage a failure here loops back to
    place: StagePlace = StagePlace.MAIN_PATH
    leaves_from: str | None = None  # an alternative path's: the stage of the main path it leaves from
    returns_to: str | None = None  # and the stage it returns to; None: further back (`loops_to`), or nowhere
    description: str | None = None  # what the step does, in one sentence
    hidden_until_started: bool = False  # an alternative path that shows only once it ran


class RunStartedInput(_Input):
    run_id: str
    worker_version: str | None = (
        None  # `<factory SHA[:12]>+<config version>`, the build id the run is pinned to; None: unversioned
    )
    # the workflow's stage manifest (`Workflow.manifest()`), stored on the run so it keeps the graph of its version
    manifest: list[ManifestEntry] | None = None


class RunFinishedInput(_Input):
    run_id: str
    outcome: RunOutcome
    end: RunEnd | None = None  # which stage ended a `needs_human` run and how, when the framework's loop knows


class RecordOutputInput(_Input):
    """A step recorded what the run produced, or how it changed: stored by `run_id` and `output.key`."""

    run_id: str
    output: RunOutput


class RunSlotInput(_Input):
    """
    The run gives its pool slot back before a long wait (`ask` False), or asks for one once it has work again (True).

    The activity returns whether the run holds a slot now, and in which pool (`fact.core.slot_grants.RunSlotAnswer`):
    asking, it may still hold the one it never gave back.
    """

    run_id: str
    ask: bool
    past_cap: bool = False  # asking, a person waits on the run: it gets a slot at once, past the pool's cap


class PoolHoldInput(_Input):
    """
    Before a step that needs the runner, whether the run's pool holds it (`read_pool_hold`, `fact.sdk.pool_holds`).

    The activity returns the hold (`fact.core.pool_pause.PoolHoldAnswer`), none when the run may go on.
    """

    run_id: str


class MisconfiguredPoolInput(_Input):
    """A runner configuration error, or an error of the workflow's code: pause the run's pool until a person resumes it."""

    run_id: str
    stage_id: str | None = None  # the step; None: raised before any
    machine: str | None = None  # the machine that lacks something; None: not known (no workspace, a GitHub job)
    reason: str  # what it lacks and how to fix it, never a value; or the code error with its file and line
    file: str | None = None  # a workflow code error's file, such as `.fact/workflows/<name>.py`; None: the machine's
    line: int | None = None


class GateOpenedInput(_Input):
    """A gate opened: its step (executor `gate`) starts waiting, and so does the run."""

    run_id: str
    stage_id: str
    attempt: int
    gate_id: str
    stage: str  # the gate's stage id, such as `needs_human`
    details: dict[str, Any] = Field(default_factory=dict)  # `GateDetails.stored`
    opened_at: datetime  # workflow time, so the step's wall time is the wait


class GateAnsweredInput(_Input):
    """A gate answered: its step ends with the decision and the wait, and the run runs again."""

    run_id: str
    step_id: str | None  # from `record_gate_opened`; None if that could not create the step
    stage_id: str
    attempt: int
    gate_id: str
    stage: str  # the gate's stage id, such as `needs_human`
    details: dict[str, Any] = Field(default_factory=dict)  # `GateDetails.stored`
    decision: GateDecision
    note: str = ""
    outcome: StepOutcome  # `passed` for approve, `needs_human` for reject
    opened_at: datetime
    answered_at: datetime
    wait_seconds: float  # human wait time: all of the step's wall time


class NotifyInput(_Input):
    """A notification for a person; a second one with the same `dedupe_key` is the same notification."""

    run_id: str
    notification_type: NotificationType
    severity: NotificationSeverity | None = None  # None: the notification type's default (`DEFAULT_SEVERITY`)
    title: str = Field(max_length=300)
    body: str = ""
    link: str | None = None
    dedupe_key: str = Field(max_length=300)  # such as `<run id>:gate:<gate id>`: one per run state
    task_key: str | None = None  # the task it is about when not its run's, such as a task the run filed
    held_reason: str | None = None  # a `task_held`'s: why its task is held
    review_reasons: list[str] | None = None  # a `prs_ready`'s: why its PRs need a review
    step_id: str | None = None  # a `secret_scrubbed`'s: the step that posted or pushed, when it has a row
    icon: NotificationIcon | None = None  # a `step_notice`'s: the icon its workflow chose
    chat: NotificationChat | None = None  # a `step_notice`'s: the chat it offers to start


class HandoffStep(_Input):
    """One agent step of a run, for its handoff note."""

    stage_id: str
    attempt: int
    outcome: StepOutcome
    summary: str = ""


class HandoffInput(_Input):
    """What a run leaves for the next run of its task at its end: rendered onto its row (`runs.handoff_note`)."""

    run_id: str
    task: Task
    outcome: RunOutcome = RunOutcome.STOPPED  # how the run ended
    summary: str = ""  # why: the `RunResult` summary, or the stop reason from the cancellation
    stage_id: str | None = None  # the last stage reached
    attempt: int | None = None
    steps: list[HandoffStep] = Field(default_factory=list)  # agent steps, in order
    prs: list[PRRef] = Field(default_factory=list)  # left open, for the next run to reuse
    pushed: dict[str, str] = Field(default_factory=dict)  # full name -> the last commit the run pushed there
    # full name -> that last commit when it is a step's uncommitted work, committed as WIP when the step did not pass
    wip: dict[str, str] = Field(default_factory=dict)


class ReportStatusInput(_Input):
    """A status change for the task's source: labels, comments, PR links or closing, as `fact.core.tasks.events`."""

    run_id: str
    project: str  # the project whose `.fact/project.yaml` names the task source
    task_key: str
    event: TaskEvent
    run_url: str = ""
    detail: str = ""  # what a gate needs from a person, or why the run ended
    prs: list[PRRef] = Field(default_factory=list)  # for `prs_opened`
    # what tells this event apart from another of the same event in the run (a gate's id), for its comment's marker
    event_key: str = ""
