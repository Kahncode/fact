"""
The contract between workflow code (`fact.sdk`) and the worker: task queues and activity names.

Workflows call activities by name, so `fact.sdk` never imports `fact.worker`; the worker registers its activities
under these names and takes their inputs (`fact.core.activity_inputs` and the other `*_inputs` modules). Each name has
an `ActivitySpec` in `fact.core.activity_specs.ACTIVITY_SPECS`: its zone, default maximum duration, retry and
cancellation, which the SDK's one call helper applies, so no workflow or step sets them by hand.
"""

from fact.core.pools import pool_slug

__all__ = [
    "AGENT_INTERRUPTED",
    "AGENT_STEP",
    "APPLY_PROPOSAL",
    "APP_SLUG",
    "BRANCH_HEADS",
    "CANCEL_GITHUB_RUNNER",
    "CAN_USE_HARNESS",
    "CHECKOUT_RESULT",
    "CHECKPOINT",
    "CLASSIFY_SIGNALS",
    "COLLECT_COMMENTS",
    "CONTROL_QUEUE",
    "DELIVER_STEERING",
    "DESCRIBE_CHANGE_SET",
    "DISCARD_PREPARED",
    "DISPATCH_GITHUB_RUNNER",
    "FACT_DIR_CHANGED",
    "FILE_FOLLOW_UPS",
    "FIRE_SCHEDULE",
    "FIRE_SCHEDULED_TASK",
    "HAS_SECRET",
    "LABEL_CHANGE_SET",
    "LAND_PLAN",
    "MERGE_CHANGE_SET",
    "MERGE_PLAN_PR",
    "NOTIFY",
    "OPEN_CHANGE_SET",
    "OPEN_PLAN_PR",
    "PAUSE_MISCONFIGURED_POOL",
    "PLACE_ATTACHED",
    "PLACE_CHAT_ACCESS",
    "POST_COMMENT",
    "POST_REPLIES",
    "PREPARE_AGENT",
    "PREPARE_CHAT",
    "PREPARE_WORKSPACE",
    "PUSH_BRANCH",
    "READ_COMPARISON",
    "READ_EXPERIMENT",
    "READ_OPEN_TASKS",
    "READ_POOL_HOLD",
    "READ_SCORE_TARGETS",
    "READ_STARTED_TASKS",
    "RECORD_EXPOSURE",
    "RECORD_GATE_ANSWERED",
    "RECORD_GATE_OPENED",
    "RECORD_MESSAGE",
    "RECORD_OUTPUT",
    "RECORD_RUN_FINISHED",
    "RECORD_RUN_SLOT",
    "RECORD_RUN_STARTED",
    "RECORD_SCORES",
    "RECORD_STEP_INSTRUCTIONS",
    "RECORD_STEP_OUTCOME",
    "REPORT_STATUS",
    "REQUEST_REVIEW",
    "RERUN_CI",
    "RESTORE_SESSION",
    "SAVE_SESSION",
    "SCRIPT_STEP",
    "SHELL_STEP",
    "STEERING_DELIVERED",
    "STORE_CHAT_FILES",
    "STORE_RESULT",
    "SYNC_BASE",
    "TEARDOWN_WORKSPACE",
    "UPDATE_CHANGE_SET",
    "WAIT_FOR_ANSWER",
    "WAIT_FOR_CI",
    "WAIT_FOR_REVIEW",
    "WORKFLOW_QUEUE_PREFIX",
    "WORKSPACE_CHANGED",
    "WORKTREE_STATES",
    "WRITE_FACT_DOCS",
    "WRITE_FAILURE_LOGS",
    "WRITE_HANDOFF",
    "WRITE_RESULTS",
    "github_runner_queue",
    "machine_of",
    "machine_queue",
    "past_cap_queue",
    "runner_queue",
    "workflow_queue",
]

CONTROL_QUEUE = "control"  # holds the GitHub App and the API; PR, tracker and bookkeeping steps
# a pool's runners poll `runner-<project>.<pool>` (`prepare_workspace`; the pool's key as `fact.core.pools.pool_slug`)
# and their machine's `runner-<project>.<pool>-<machine id>`: every other workspace activity of a run it prepared
RUNNER_QUEUE_PREFIX = "runner-"
PAST_CAP_QUEUE_PREFIX = "past-cap-"  # `past-cap-<project>.<pool>`: a light workspace prepared past the pool's cap
WORKFLOW_QUEUE_PREFIX = "wf-"  # each project's workflows run on `wf-<project>`, one worker deployment per project
# the built-in workflow a scheduled task's Temporal Schedule starts at each fire, on its project's `builtin-<project>`
FIRE_SCHEDULE = "fire_schedule"

PREPARE_WORKSPACE = "prepare_workspace"
# a chat's session prepared while the person types (`fact.core.prepared_sessions`): its workspace, with no slot and no
# step, on the pool's past-cap queue; its agent started, on the machine's; removed once no first message took it
PREPARE_CHAT = "prepare_chat"
PREPARE_AGENT = "prepare_agent"
DISCARD_PREPARED = "discard_prepared"
TEARDOWN_WORKSPACE = "teardown_workspace"
SAVE_SESSION = "save_session"  # an agent session's file to the artifact store, before a long wait's teardown
RESTORE_SESSION = "restore_session"  # and back into the fresh workspace
AGENT_STEP = "agent_step"
# what a workflow asks the machine holding its workspace, to choose a session's harness (`fact.sdk.run_machine`)
HAS_SECRET = "has_secret"  # noqa: S105 - an activity's name
CAN_USE_HARNESS = "can_use_harness"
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
# a dry run's end: each repository's commits since its base as a git bundle in the artifact store (`fact.core.dry_run`)
STORE_RESULT = "store_result"
# a scoring run's workspace put at one scored run's result: its pushed head, or its base with its bundle applied
CHECKOUT_RESULT = "checkout_result"
READ_SCORE_TARGETS = "read_score_targets"  # what a scoring run scores: each scored run's facts (`fact.core.scorers`)
RECORD_SCORES = "record_scores"  # a scoring run's scores, each scored run's through `PUT /runs/{id}/scores`
# the run reached an experiment's branch (`self.experiment`): its arm and stage, once per experiment (`fact.core.exposures`)
RECORD_EXPOSURE = "record_exposure"
# what an analysis run analyses: its experiment's description, exposed runs per arm and sampled transcripts
READ_COMPARISON = "read_comparison"
READ_EXPERIMENT = "read_experiment"
BRANCH_HEADS = "branch_heads"  # the commit each clone has checked out: where a step limited to paths started
LAND_PLAN = "land_plan"  # a planning session's commit: its work branches merged with the default branch and pushed
# then each work branch's PR, opened and checked from GitHub's list of its files, and squash-merged
OPEN_PLAN_PR = "open_plan_pr"
MERGE_PLAN_PR = "merge_plan_pr"
# the tree of each clone's files as they are, uncommitted and untracked ones included: where a read-only step started
WORKTREE_STATES = "worktree_states"
OPEN_CHANGE_SET = "open_change_set"
WAIT_FOR_CI = "wait_for_ci"  # one poll of the wait; the workflow sleeps between polls
# the whole logs of what failed (a check, a CI job), from the artifact store into the run's workspace, for the fix to read
WRITE_FAILURE_LOGS = "write_failure_logs"
# the runs a results chat is about and their transcripts, into its workspace (`fact.core.results_files`)
WRITE_RESULTS = "write_results"
WRITE_FACT_DOCS = "write_fact_docs"  # fact's docs for agents, into a workspace (`fact.core.fact_docs`)
PLACE_ATTACHED = "place_attached"  # the files a person attached, in the workspace (`fact.core.attached_files`)
# the token a chat's turn reads fact with, in the workspace (`fact.core.chat_access`)
PLACE_CHAT_ACCESS = "place_chat_access"
STORE_CHAT_FILES = "store_chat_files"  # the files a chat's reply shows, before it is recorded (`fact.core.chat_files`)
# the failed jobs of the head commit's Actions runs, re-run once for a cause outside the change (`fact.sdk.ci_reruns`)
RERUN_CI = "rerun_ci"
DESCRIBE_CHANGE_SET = "describe_change_set"
WAIT_FOR_REVIEW = "wait_for_review"  # one round of polls per attempt, retried until something happens
MERGE_CHANGE_SET = "merge_change_set"
SYNC_BASE = "sync_base"
RECORD_RUN_STARTED = "record_run_started"
RECORD_RUN_FINISHED = "record_run_finished"
RECORD_RUN_SLOT = "record_run_slot"  # give the run's pool slot back, or ask for one (`fact.sdk.slots`)
# whether the run's pool holds it before its next step that needs the runner (`fact.sdk.pool_holds`)
READ_POOL_HOLD = "read_pool_hold"
# a runner configuration error a step raised: the run's pool is paused until a person resumes it
PAUSE_MISCONFIGURED_POOL = "pause_misconfigured_pool"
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
# write a planning proposal through the task source (`fact.core.proposal_apply`), after a person applied it
APPLY_PROPOSAL = "apply_proposal"
# file the follow-ups a run's agents left as one idea task, at its end (`fact.core.follow_ups`)
FILE_FOLLOW_UPS = "file_follow_ups"
# read the project's open tasks from the API's mirror, for the `dedupe` session that checks the follow-ups against them
READ_OPEN_TASKS = "read_open_tasks"
# read which tasks a run that is not a planning run has started, for a planning commit's check before it lands
READ_STARTED_TASKS = "read_started_tasks"
CLASSIFY_SIGNALS = "classify_signals"
LABEL_CHANGE_SET = "label_change_set"
UPDATE_CHANGE_SET = "update_change_set"
COLLECT_COMMENTS = "collect_comments"
POST_REPLIES = "post_replies"
POST_COMMENT = "post_comment"
REQUEST_REVIEW = "request_review"
WAIT_FOR_ANSWER = "wait_for_answer"
APP_SLUG = "app_slug"
FIRE_SCHEDULED_TASK = "fire_scheduled_task"  # `fire_schedule`'s one activity: tells the API the task is due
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


def machine_of(queue: str | None, pool: str) -> str | None:
    """Return the machine whose `machine_queue` of `pool` this is; None for any other queue (a GitHub job's)."""
    prefix = machine_queue(pool, "")
    return queue.removeprefix(prefix) or None if queue is not None and queue.startswith(prefix) else None
