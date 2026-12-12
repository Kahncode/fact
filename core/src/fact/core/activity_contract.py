"""
The contract between workflow code (`fact.sdk`) and the worker: task queues, activity names, specs and inputs.

Workflows call activities by name, so `fact.sdk` never imports `fact.worker`; the worker registers its activities
under these names and takes these inputs (`fact.core.activity_inputs`, re-exported here). Each name has an
`ActivitySpec` in `SPECS`: its zone, default maximum duration, retry and cancellation, which the SDK's one call helper
applies, so no workflow or step sets them by hand. Every activity heartbeats (the worker's framework does it), so the
heartbeat timeout is the framework's, not the spec's.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from fact.core.activity_inputs import (
    AgentStepInput,
    BranchHeadsInput,
    Check,
    CheckpointInput,
    CheckpointResult,
    CheckResult,
    ClassifySignalsInput,
    CriterionResult,
    DeliverSteeringInput,
    FactDirChangedInput,
    GateAnsweredInput,
    GateOpenedInput,
    HandoffInput,
    HandoffStep,
    LandPlanInput,
    LandPlanResult,
    ManifestEntry,
    MergeChangeSetInput,
    MergePlanPRInput,
    MergePlanPRResult,
    MergeResult,
    NotifyInput,
    OpenPlanPRInput,
    OpenPlanPRResult,
    PostCostCommentInput,
    PushBranchInput,
    RecordOutputInput,
    ReportStatusInput,
    RunFinishedInput,
    RunSlotInput,
    RunStartedInput,
    ScriptStepInput,
    ShellStepInput,
    SteeringDeliveredInput,
    StepInstructionsInput,
    StepNotice,
    StepOutcomeInput,
    SyncBaseInput,
    TaskEvent,
    WorkspaceChangedInput,
)
from fact.core.change_set_inputs import (
    ChangeSetFacts,
    CILogsInput,
    CIPoll,
    DescribeChangeSetInput,
    LabelChangeSetInput,
    OpenChangeSetInput,
    PRDescription,
    WaitForCIInput,
)
from fact.core.conversation import RecordMessageInput
from fact.core.follow_ups import FileFollowUpsInput, FileFollowUpsResult, OpenTasks, OpenTasksInput
from fact.core.github_runner_inputs import CancelGitHubRunnerInput, DispatchGitHubRunnerInput
from fact.core.pools import pool_slug
from fact.core.proposal import ApplyProposalInput, ApplyResult
from fact.core.review_inputs import (
    AppSlugInput,
    AwaitedApproval,
    CollectCommentsInput,
    Comment,
    CommentType,
    PostCommentInput,
    PostRepliesInput,
    Reply,
    RequestReviewInput,
    ReviewEvent,
    ReviewEventType,
    WaitForAnswerInput,
    WaitForReviewInput,
)
from fact.core.session_inputs import SessionFileInput
from fact.core.types import MergeMethod

__all__ = [
    "ACTIVATE_PROJECT",
    "ACTIVITY_SPECS",
    "AGENT_INTERRUPTED",
    "AGENT_STEP",
    "ANSWER_TIMEOUT",
    "APPLY_PROPOSAL",
    "APP_SLUG",
    "BRANCH_HEADS",
    "CANCEL_GITHUB_RUNNER",
    "CHECKPOINT",
    "CLASSIFY_SIGNALS",
    "COLLECT_COMMENTS",
    "CONTROL_DURATION",
    "CONTROL_QUEUE",
    "DELIVER_STEERING",
    "DESCRIBE_CHANGE_SET",
    "DETECT_HOME",
    "DISPATCH_GITHUB_RUNNER",
    "FACTORY_QUEUE",
    "FACT_DIR_CHANGED",
    "FILE_FOLLOW_UPS",
    "FIRE_SCHEDULE",
    "FIRE_SCHEDULED_TASK",
    "HEARTBEAT_INTERVAL",
    "HEARTBEAT_TIMEOUT",
    "INFRA_RETRY",
    "LABEL_CHANGE_SET",
    "LAND_PLAN",
    "LONG_WAIT_RETRY",
    "MERGE_CHANGE_SET",
    "MERGE_PLAN_PR",
    "NOTHING_YET",
    "NOTIFY",
    "NO_RETRY",
    "OPEN_CHANGE_SET",
    "OPEN_PLAN_PR",
    "POLL_RETRY",
    "POST_COMMENT",
    "POST_COST_COMMENT",
    "POST_REPLIES",
    "PREPARE_WORKSPACE",
    "PUSH_BRANCH",
    "READ_OPEN_TASKS",
    "RECORD_GATE_ANSWERED",
    "RECORD_GATE_OPENED",
    "RECORD_MESSAGE",
    "RECORD_OUTPUT",
    "RECORD_RUN_FINISHED",
    "RECORD_RUN_SLOT",
    "RECORD_RUN_STARTED",
    "RECORD_STEP_INSTRUCTIONS",
    "RECORD_STEP_OUTCOME",
    "REPORT_STATUS",
    "REPOSITORY_SETUP",
    "REQUEST_REVIEW",
    "RESTORE_SESSION",
    "REVIEW_POLL",
    "REVIEW_TIMEOUT",
    "SAVE_SESSION",
    "SCRIPT_STEP",
    "SEED_HOME",
    "SHELL_STEP",
    "STEERING_DELIVERED",
    "SYNC_BASE",
    "TEARDOWN_WORKSPACE",
    "WAIT_FOR_ANSWER",
    "WAIT_FOR_CI",
    "WAIT_FOR_REVIEW",
    "WORKFLOW_QUEUE_PREFIX",
    "WORKSPACE_CHANGED",
    "WORKTREE_STATES",
    "WRITE_CI_LOGS",
    "WRITE_HANDOFF",
    "ActivitySpec",
    "AgentStepInput",
    "AppSlugInput",
    "ApplyProposalInput",
    "ApplyResult",
    "AwaitedApproval",
    "BranchHeadsInput",
    "CILogsInput",
    "CIPoll",
    "CancelGitHubRunnerInput",
    "Cancellation",
    "ChangeSetFacts",
    "Check",
    "CheckResult",
    "CheckpointInput",
    "CheckpointResult",
    "ClassifySignalsInput",
    "CollectCommentsInput",
    "Comment",
    "CommentType",
    "CriterionResult",
    "DeliverSteeringInput",
    "DescribeChangeSetInput",
    "DispatchGitHubRunnerInput",
    "FactDirChangedInput",
    "FileFollowUpsInput",
    "FileFollowUpsResult",
    "GateAnsweredInput",
    "GateOpenedInput",
    "HandoffInput",
    "HandoffStep",
    "LabelChangeSetInput",
    "LandPlanInput",
    "LandPlanResult",
    "ManifestEntry",
    "MergeChangeSetInput",
    "MergeMethod",
    "MergePlanPRInput",
    "MergePlanPRResult",
    "MergeResult",
    "NotifyInput",
    "OpenChangeSetInput",
    "OpenPlanPRInput",
    "OpenPlanPRResult",
    "OpenTasks",
    "OpenTasksInput",
    "PRDescription",
    "PostCommentInput",
    "PostCostCommentInput",
    "PostRepliesInput",
    "PushBranchInput",
    "RecordMessageInput",
    "RecordOutputInput",
    "Reply",
    "ReportStatusInput",
    "RequestReviewInput",
    "Retry",
    "ReviewEvent",
    "ReviewEventType",
    "RunFinishedInput",
    "RunSlotInput",
    "RunStartedInput",
    "ScriptStepInput",
    "SessionFileInput",
    "ShellStepInput",
    "SteeringDeliveredInput",
    "StepInstructionsInput",
    "StepNotice",
    "StepOutcomeInput",
    "SyncBaseInput",
    "TaskEvent",
    "UnknownActivityError",
    "WaitForAnswerInput",
    "WaitForCIInput",
    "WaitForReviewInput",
    "WorkspaceChangedInput",
    "Zone",
    "github_runner_queue",
    "machine_queue",
    "past_cap_queue",
    "runner_queue",
    "spec_for",
    "workflow_queue",
]

CONTROL_QUEUE = "control"  # holds the GitHub App and the API; PR, tracker and bookkeeping steps
# a pool's runners poll `runner-<project>.<pool>` (`prepare_workspace`; the pool's key as `fact.core.pools.pool_slug`)
# and their machine's `runner-<project>.<pool>-<machine id>`: every other workspace activity of a run it prepared
RUNNER_QUEUE_PREFIX = "runner-"
PAST_CAP_QUEUE_PREFIX = "past-cap-"  # `past-cap-<project>.<pool>`: a light workspace prepared past the pool's cap
WORKFLOW_QUEUE_PREFIX = "wf-"  # each project's workflows run on `wf-<project>`, one worker deployment per project
# the factory's own workflow (`fire_schedule`) and its activity: served unversioned by the current control worker
FACTORY_QUEUE = "factory"
FIRE_SCHEDULE = "fire_schedule"  # the factory workflow a scheduled task's Temporal Schedule starts at each fire

PREPARE_WORKSPACE = "prepare_workspace"
TEARDOWN_WORKSPACE = "teardown_workspace"
SAVE_SESSION = "save_session"  # an agent session's file to the artifact store, before a long wait's teardown
RESTORE_SESSION = "restore_session"  # and back into the fresh workspace
AGENT_STEP = "agent_step"
# a person's instruction into an agent step's running session: appended to its `FACT_HARNESS_STEERING`, then waited on
# until the session took it (True), its harness ended (False) or the workflow cancels it once the step ended
DELIVER_STEERING = "deliver_steering"
STEERING_DELIVERED = "steering_delivered"  # the instructions an ended agent step's session took, from its events file
SHELL_STEP = "shell_step"
FACT_DIR_CHANGED = "fact_dir_changed"  # whether a run's change touches `.fact/`, so its checks run `fact.sdk.check`
SCRIPT_STEP = "script_step"  # a project `Script` step, by the step protocol
PUSH_BRANCH = "push_branch"
CHECKPOINT = "checkpoint"  # push every task branch with commits the run has not pushed, at the end of a writing step
# whether the run has a change at all: without one, the steps that check, review or ship it do nothing
WORKSPACE_CHANGED = "workspace_changed"
BRANCH_HEADS = "branch_heads"  # the commit each clone has checked out: where a step limited to paths started
LAND_PLAN = "land_plan"  # a planning session's commit: its work branches merged with the default branch and pushed
# then each work branch's PR, opened and checked from GitHub's list of its files, and squash-merged
OPEN_PLAN_PR = "open_plan_pr"
MERGE_PLAN_PR = "merge_plan_pr"
# the tree of each clone's files as they are, uncommitted and untracked ones included: where a read-only step started
WORKTREE_STATES = "worktree_states"
OPEN_CHANGE_SET = "open_change_set"
POST_COST_COMMENT = "post_cost_comment"
WAIT_FOR_CI = "wait_for_ci"  # one poll of the wait; the workflow sleeps between polls
# the failed jobs' whole logs, from the artifact store into the run's workspace, for the CI fix to read
WRITE_CI_LOGS = "write_ci_logs"
DESCRIBE_CHANGE_SET = "describe_change_set"
WAIT_FOR_REVIEW = "wait_for_review"  # one round of polls per attempt, retried until something happens
MERGE_CHANGE_SET = "merge_change_set"
SYNC_BASE = "sync_base"
RECORD_RUN_STARTED = "record_run_started"
RECORD_RUN_FINISHED = "record_run_finished"
RECORD_RUN_SLOT = "record_run_slot"  # give the run's pool slot back, or ask for one (`fact.sdk.slots`)
RECORD_GATE_OPENED = "record_gate_opened"
RECORD_GATE_ANSWERED = "record_gate_answered"
RECORD_OUTPUT = "record_output"
RECORD_MESSAGE = "record_message"  # a message joins the task's conversation (`fact.core.conversation`)
# every instruction an agent step's session received, recorded on its row once the step ended
RECORD_STEP_INSTRUCTIONS = "record_step_instructions"
RECORD_STEP_OUTCOME = (
    "record_step_outcome"  # the workflow corrects a reported step (a Script result that does not match)
)
NOTIFY = "notify"
WRITE_HANDOFF = "write_handoff"
REPORT_STATUS = "report_status"
# write a planning proposal through the task source (`fact.core.tasks.proposals`), after a person applied it
APPLY_PROPOSAL = "apply_proposal"
# file the follow-ups a run's agents left as one idea task, at its end (`fact.core.follow_ups`)
FILE_FOLLOW_UPS = "file_follow_ups"
# read the project's open tasks from the API's mirror, for the `dedupe` session that checks the follow-ups against them
READ_OPEN_TASKS = "read_open_tasks"
CLASSIFY_SIGNALS = "classify_signals"
LABEL_CHANGE_SET = "label_change_set"
COLLECT_COMMENTS = "collect_comments"
POST_REPLIES = "post_replies"
POST_COMMENT = "post_comment"
REQUEST_REVIEW = "request_review"
WAIT_FOR_ANSWER = "wait_for_answer"
APP_SLUG = "app_slug"
FIRE_SCHEDULED_TASK = "fire_scheduled_task"  # `fire_schedule`'s one activity: tells the API the task is due
# the factory's `onboard` workflow (`fact.core.onboarding`): read the home on GitHub, give an empty one its first
# commit, and make the project active once its `.fact/` is merged
DETECT_HOME = "detect_home"
SEED_HOME = "seed_home"
ACTIVATE_PROJECT = "activate_project"
REPOSITORY_SETUP = "repository_setup"  # the setup checklist of each repository, read from GitHub: advice only
# a `github` pool's run: dispatch the project's runner workflow once and record its Actions run; cancel it at the end
DISPATCH_GITHUB_RUNNER = "dispatch_github_runner"
CANCEL_GITHUB_RUNNER = "cancel_github_runner"

# `agent_step` fails with this ApplicationError type when the worker stops during the session; `details[0]` is the
# session id to resume. A worker that dies outright surfaces as a heartbeat timeout whose last heartbeat details carry
# `(progress, session_id)`, the details the step hands the worker's heartbeat wrapper.
AGENT_INTERRUPTED = "AgentInterrupted"
# `push_branch` fails with this non-retryable ApplicationError type when the pushed commits hold a secret the runner
# holds (`fact.worker.push_check`): nothing was pushed, and the run ends `needs_human`; the message names the commit,
# file, line and secret, never its value.
PUSH_SECRET_REFUSED = "PushSecretRefused"  # noqa: S105 - an error type, not a secret

HEARTBEAT_INTERVAL = timedelta(seconds=30)  # the worker heartbeats every running activity this often
HEARTBEAT_TIMEOUT = timedelta(minutes=2)  # an attempt not heard from for this long is given up and retried

# `control`: the control queue; `workspace`: the queue the run's `WorkspaceHandle` names (its runner machine's), or
# for `prepare_workspace` before the run has one, its pool's `runner-<pool>`
Zone = Literal["control", "workspace"]
# `wait`: a canceled activity is awaited until it has stopped, so nothing it does overlaps what comes next;
# `try`: the workflow goes on at once
Cancellation = Literal["wait", "try"]


@dataclass(frozen=True)
class Retry:
    """A retry policy; `maximum_attempts` 0 retries until the activity's maximum duration has passed."""

    maximum_attempts: int
    initial_interval: timedelta = timedelta(seconds=5)
    maximum_interval: timedelta = timedelta(minutes=2)


NO_RETRY = Retry(maximum_attempts=1)  # agent sessions are resumed only by `AgentSteps.session`, deliberately
INFRA_RETRY = Retry(maximum_attempts=5)  # only infrastructure errors raise, and those may pass on retry
LONG_WAIT_RETRY = Retry(maximum_attempts=0)  # a wait of days outlives worker restarts
REVIEW_POLL = timedelta(seconds=60)  # between two rounds of `wait_for_review`
# a wait whose every attempt is one poll: an attempt that finds nothing yet fails (`NOTHING_YET`), and Temporal's retry
# timer waits for the next poll on the server, holding no worker slot and adding nothing to the run's history
POLL_RETRY = Retry(maximum_attempts=0, initial_interval=REVIEW_POLL, maximum_interval=REVIEW_POLL)
NOTHING_YET = "NothingYet"  # the error type of a poll that found nothing yet


@dataclass(frozen=True)
class ActivitySpec:
    """
    How an activity runs: where, for how long at most (a step may ask for another), its retries and cancellation.

    `attempt_duration` bounds each attempt of an activity with unlimited retries, whose `max_duration` bounds them
    all; None: `max_duration` bounds each attempt too.
    """

    zone: Zone
    max_duration: timedelta
    retry: Retry = INFRA_RETRY
    cancellation: Cancellation = "try"
    attempt_duration: timedelta | None = None


CONTROL_DURATION = timedelta(minutes=10)
REVIEW_TIMEOUT = timedelta(days=30)  # all of a run's waits for review together; then the run fails
ANSWER_TIMEOUT = timedelta(days=30)  # one wait for comments answering a question; the gate itself stays open
_CONTROL = ActivitySpec("control", CONTROL_DURATION)

ACTIVITY_SPECS: dict[str, ActivitySpec] = {
    # on the pool's queue (`runner-<pool>`) while the run has no handle, then on the machine's that returned it; a
    # stale attempt must stop before its retry, which returns its workspace
    PREPARE_WORKSPACE: ActivitySpec("workspace", CONTROL_DURATION, cancellation="wait"),
    TEARDOWN_WORKSPACE: ActivitySpec("workspace", CONTROL_DURATION),
    SAVE_SESSION: ActivitySpec("workspace", CONTROL_DURATION),  # one file through the runner, then an upload
    RESTORE_SESSION: ActivitySpec("workspace", CONTROL_DURATION),
    # a stop tears the workspace down only once the session, the check or git has stopped in it
    AGENT_STEP: ActivitySpec("workspace", timedelta(minutes=60), NO_RETRY, "wait"),
    # as long as its agent step at most (the workflow passes the step's); a retry appends nothing twice
    DELIVER_STEERING: ActivitySpec("workspace", timedelta(minutes=60)),
    STEERING_DELIVERED: ActivitySpec("workspace", CONTROL_DURATION),  # reads the attempt's events file only
    SHELL_STEP: ActivitySpec("workspace", timedelta(minutes=16), cancellation="wait"),
    FACT_DIR_CHANGED: ActivitySpec("workspace", CONTROL_DURATION),  # reads the diff only
    # a step's `max_duration` replaces the default; only an infrastructure error (the runner) is retried
    SCRIPT_STEP: ActivitySpec("workspace", timedelta(minutes=16), cancellation="wait"),
    SYNC_BASE: ActivitySpec("workspace", timedelta(minutes=30), cancellation="wait"),  # a fetch and a merge per repo
    # git in the run's clone: through the runner, so on the run's queue (`docker`: in its container)
    PUSH_BRANCH: ActivitySpec("workspace", timedelta(minutes=30), cancellation="wait"),  # LFS uploads may be large
    CHECKPOINT: ActivitySpec("workspace", timedelta(minutes=30), cancellation="wait"),  # pushes, like `push_branch`
    BRANCH_HEADS: ActivitySpec("workspace", CONTROL_DURATION),  # reads each clone's HEAD only
    LAND_PLAN: ActivitySpec("workspace", timedelta(minutes=30), cancellation="wait"),  # pushes, like `checkpoint`
    WORKTREE_STATES: ActivitySpec("workspace", CONTROL_DURATION),  # hashes each clone's files, in a scratch index
    WORKSPACE_CHANGED: ActivitySpec("workspace", CONTROL_DURATION),  # reads each clone's status only
    OPEN_PLAN_PR: _CONTROL,  # reuses the work branch's open PR
    MERGE_PLAN_PR: _CONTROL,  # an already merged PR is merged
    CLASSIFY_SIGNALS: _CONTROL,  # reads the PRs' files and the API snapshot from GitHub, never the workspace
    OPEN_CHANGE_SET: _CONTROL,  # reads the pushed branch from GitHub
    LABEL_CHANGE_SET: _CONTROL,
    POST_COST_COMMENT: _CONTROL,
    DESCRIBE_CHANGE_SET: ActivitySpec("workspace", CONTROL_DURATION),  # reads the project's template in its clone
    WRITE_CI_LOGS: ActivitySpec("workspace", CONTROL_DURATION),  # downloads, then a write through the runner each
    WAIT_FOR_CI: _CONTROL,  # one poll (and the failed jobs' logs once CI is over): no activity is held for the wait
    # each attempt one round of polls over the open PRs; the run passes what is left of its 30 days
    WAIT_FOR_REVIEW: ActivitySpec("control", REVIEW_TIMEOUT, POLL_RETRY, attempt_duration=CONTROL_DURATION),
    MERGE_CHANGE_SET: _CONTROL,
    RECORD_RUN_STARTED: _CONTROL,
    RECORD_RUN_FINISHED: _CONTROL,
    RECORD_RUN_SLOT: _CONTROL,
    RECORD_GATE_OPENED: _CONTROL,
    RECORD_GATE_ANSWERED: _CONTROL,
    RECORD_OUTPUT: _CONTROL,
    RECORD_MESSAGE: _CONTROL,
    RECORD_STEP_OUTCOME: _CONTROL,
    RECORD_STEP_INSTRUCTIONS: _CONTROL,  # replaces the row's list: a retry is harmless
    NOTIFY: _CONTROL,
    WRITE_HANDOFF: _CONTROL,
    REPORT_STATUS: _CONTROL,
    APPLY_PROPOSAL: _CONTROL,  # idempotent: a retry finds what an earlier attempt created
    FILE_FOLLOW_UPS: _CONTROL,  # idempotent, like `apply_proposal`
    READ_OPEN_TASKS: _CONTROL,  # reads only
    COLLECT_COMMENTS: _CONTROL,
    POST_REPLIES: _CONTROL,
    POST_COMMENT: _CONTROL,
    REQUEST_REVIEW: _CONTROL,
    WAIT_FOR_ANSWER: ActivitySpec("control", ANSWER_TIMEOUT, LONG_WAIT_RETRY),
    APP_SLUG: _CONTROL,
    FIRE_SCHEDULED_TASK: _CONTROL,  # on `FACTORY_QUEUE`, beside its workflow: one call to the API
    DETECT_HOME: _CONTROL,  # reads only
    SEED_HOME: _CONTROL,  # idempotent: a home with a commit is left as it is
    ACTIVATE_PROJECT: _CONTROL,  # idempotent: activating again records the repositories again
    REPOSITORY_SETUP: _CONTROL,  # reads only
    DISPATCH_GITHUB_RUNNER: _CONTROL,  # idempotent: an attempt finds the Actions run an earlier one dispatched
    CANCEL_GITHUB_RUNNER: _CONTROL,  # an Actions run already completed is left as it is
}


class UnknownActivityError(KeyError):
    """An activity name with no `ActivitySpec`: declare it in `ACTIVITY_SPECS` before calling or registering it."""


def spec_for(name: str) -> ActivitySpec:
    """Return the spec of activity `name`; raise `UnknownActivityError` when it has none."""
    try:
        return ACTIVITY_SPECS[name]
    except KeyError:
        msg = f"activity {name!r} has no spec in fact.core.activity_contract.ACTIVITY_SPECS"
        raise UnknownActivityError(msg) from None


def workflow_queue(project: str) -> str:
    """Task queue (and worker deployment name) of a project's workflow worker."""
    return f"{WORKFLOW_QUEUE_PREFIX}{project}"


def runner_queue(pool: str) -> str:
    """Task queue of a runner pool's (by its key) workspace activities: every runner serving the pool polls it."""
    return f"{RUNNER_QUEUE_PREFIX}{pool_slug(pool)}"


def past_cap_queue(pool: str) -> str:
    """
    Task queue of a pool's workspaces prepared past its cap, for a run a person waits on (a light workspace).

    Every runner serving the pool polls it without waiting for a free slot (`fact.worker.slots`).
    """
    return f"{PAST_CAP_QUEUE_PREFIX}{pool_slug(pool)}"


def github_runner_queue(run_id: str) -> str:
    """Task queue of one run on a `github` pool: its GitHub Actions job is the only runner polling it."""
    return f"{RUNNER_QUEUE_PREFIX}github-{run_id}"


def machine_queue(pool: str, machine: str) -> str:
    """Task queue of one runner machine of a pool: every workspace activity of the runs it prepared goes there."""
    return f"{runner_queue(pool)}-{machine}"
