"""
How each activity runs: its zone, default maximum duration, retry and cancellation (`ActivitySpec`, in `ACTIVITY_SPECS`).

The SDK's one call helper applies them, so no workflow or step sets them by hand. Every activity heartbeats (the worker's
framework does it), so the heartbeat timeout is the framework's, not the spec's. The activities' names are in
`fact.core.activity_contract`.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from fact.core.activity_contract import (
    AGENT_STEP,
    APP_SLUG,
    APPLY_PROPOSAL,
    BRANCH_HEADS,
    CAN_USE_HARNESS,
    CANCEL_GITHUB_RUNNER,
    CHECKOUT_RESULT,
    CHECKPOINT,
    CLASSIFY_SIGNALS,
    COLLECT_COMMENTS,
    DELIVER_STEERING,
    DESCRIBE_CHANGE_SET,
    DISCARD_PREPARED,
    DISPATCH_GITHUB_RUNNER,
    FACT_DIR_CHANGED,
    FILE_FOLLOW_UPS,
    FIRE_SCHEDULED_TASK,
    HAS_SECRET,
    LABEL_CHANGE_SET,
    LAND_PLAN,
    MERGE_CHANGE_SET,
    MERGE_PLAN_PR,
    NOTIFY,
    OPEN_CHANGE_SET,
    OPEN_PLAN_PR,
    PAUSE_MISCONFIGURED_POOL,
    PLACE_ATTACHED,
    PLACE_CHAT_ACCESS,
    POST_COMMENT,
    POST_REPLIES,
    PREPARE_AGENT,
    PREPARE_CHAT,
    PREPARE_WORKSPACE,
    PUSH_BRANCH,
    READ_COMPARISON,
    READ_EXPERIMENT,
    READ_OPEN_TASKS,
    READ_POOL_HOLD,
    READ_SCORE_TARGETS,
    READ_STARTED_TASKS,
    RECORD_EXPOSURE,
    RECORD_GATE_ANSWERED,
    RECORD_GATE_OPENED,
    RECORD_MESSAGE,
    RECORD_OUTPUT,
    RECORD_RUN_FINISHED,
    RECORD_RUN_SLOT,
    RECORD_RUN_STARTED,
    RECORD_SCORES,
    RECORD_STEP_INSTRUCTIONS,
    RECORD_STEP_OUTCOME,
    REPORT_STATUS,
    REQUEST_REVIEW,
    RERUN_CI,
    RESTORE_SESSION,
    SAVE_SESSION,
    SCRIPT_STEP,
    SHELL_STEP,
    STEERING_DELIVERED,
    STORE_CHAT_FILES,
    STORE_RESULT,
    SYNC_BASE,
    TEARDOWN_WORKSPACE,
    UPDATE_CHANGE_SET,
    WAIT_FOR_ANSWER,
    WAIT_FOR_CI,
    WAIT_FOR_REVIEW,
    WORKSPACE_CHANGED,
    WORKTREE_STATES,
    WRITE_FACT_DOCS,
    WRITE_FAILURE_LOGS,
    WRITE_HANDOFF,
    WRITE_RESULTS,
)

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
# past an agent or shell step's own time limit, which the worker enforces: enough to stop the step, collect its result
# and upload it, so the activity's timeout fires only for a dead worker
LIMIT_MARGIN = timedelta(minutes=5)
NOTHING_YET = "NothingYet"  # the error type of a poll that found nothing yet


@dataclass(frozen=True)
class ActivitySpec:
    """
    How an activity runs: where, for how long at most (a step may ask for another), its retries and cancellation.

    `attempt_duration` bounds each attempt of an activity with unlimited retries, whose `max_duration` bounds them
    all; None: `max_duration` bounds each attempt too.

    `external`: it has an effect outside the run (GitHub, the tracker, a person, the project's state): a dry run never
    calls it, and its step gets a stub result instead (`fact.sdk.activities.call_activity`, `fact.core.dry_run`).
    """

    zone: Zone
    max_duration: timedelta
    retry: Retry = INFRA_RETRY
    cancellation: Cancellation = "try"
    attempt_duration: timedelta | None = None
    external: bool = False


CONTROL_DURATION = timedelta(minutes=10)
REVIEW_TIMEOUT = timedelta(days=30)  # all of a run's waits for review together; then the run fails
ANSWER_TIMEOUT = timedelta(days=30)  # one wait for comments answering a question; the gate itself stays open
_CONTROL = ActivitySpec("control", CONTROL_DURATION)
_EXTERNAL = ActivitySpec("control", CONTROL_DURATION, external=True)  # writes GitHub, the tracker or tells a person

ACTIVITY_SPECS: dict[str, ActivitySpec] = {
    # on the pool's queue (`runner-<pool>`) while the run has no handle, then on the machine's that returned it; a
    # stale attempt must stop before its retry, which returns its workspace
    PREPARE_WORKSPACE: ActivitySpec("workspace", CONTROL_DURATION, cancellation="wait"),
    TEARDOWN_WORKSPACE: ActivitySpec("workspace", CONTROL_DURATION),
    # a prepared chat's (`fact.core.prepared_sessions`): one attempt each, as a person types; a failure prepares less
    PREPARE_CHAT: ActivitySpec("workspace", timedelta(minutes=5), NO_RETRY, "wait"),
    PREPARE_AGENT: ActivitySpec("workspace", timedelta(minutes=2), NO_RETRY, "wait"),
    DISCARD_PREPARED: ActivitySpec("workspace", CONTROL_DURATION),
    SAVE_SESSION: ActivitySpec("workspace", CONTROL_DURATION),  # one file through the runner, then an upload
    RESTORE_SESSION: ActivitySpec("workspace", CONTROL_DURATION),
    # a stop tears the workspace down only once the session, the check or git has stopped in it
    AGENT_STEP: ActivitySpec("workspace", timedelta(minutes=60) + LIMIT_MARGIN, NO_RETRY, "wait"),
    HAS_SECRET: ActivitySpec("workspace", CONTROL_DURATION),  # reads the runner's env files only
    CAN_USE_HARNESS: ActivitySpec("workspace", CONTROL_DURATION),  # and looks its CLI up in the sandbox
    # as long as its agent step at most (the workflow passes the step's); a retry appends nothing twice
    DELIVER_STEERING: ActivitySpec("workspace", timedelta(minutes=60) + LIMIT_MARGIN),
    STEERING_DELIVERED: ActivitySpec("workspace", CONTROL_DURATION),  # reads the attempt's events file only
    SHELL_STEP: ActivitySpec("workspace", timedelta(minutes=15) + LIMIT_MARGIN, cancellation="wait"),
    FACT_DIR_CHANGED: ActivitySpec("workspace", CONTROL_DURATION),  # reads the diff only
    # a step's `max_duration` replaces the default; only an infrastructure error (the runner) is retried
    SCRIPT_STEP: ActivitySpec("workspace", timedelta(minutes=16), cancellation="wait"),
    SYNC_BASE: ActivitySpec("workspace", timedelta(minutes=30), cancellation="wait"),  # a fetch and a merge per repo
    # git in the run's clone: through the runner, so on the run's queue (`docker`: in its container)
    PUSH_BRANCH: ActivitySpec(
        "workspace", timedelta(minutes=30), cancellation="wait", external=True
    ),  # LFS uploads may be large
    CHECKPOINT: ActivitySpec(
        "workspace", timedelta(minutes=30), cancellation="wait", external=True
    ),  # pushes, like `push_branch`
    BRANCH_HEADS: ActivitySpec("workspace", CONTROL_DURATION),  # reads each clone's HEAD only
    LAND_PLAN: ActivitySpec(
        "workspace", timedelta(minutes=30), cancellation="wait", external=True
    ),  # pushes, like `checkpoint`
    WORKTREE_STATES: ActivitySpec("workspace", CONTROL_DURATION),  # hashes each clone's files, in a scratch index
    WORKSPACE_CHANGED: ActivitySpec("workspace", CONTROL_DURATION),  # reads each clone's status only
    STORE_RESULT: ActivitySpec("workspace", timedelta(minutes=30)),  # a bundle and an upload per repository
    CHECKOUT_RESULT: ActivitySpec("workspace", CONTROL_DURATION, cancellation="wait"),  # a download and git per repo
    OPEN_PLAN_PR: _EXTERNAL,  # reuses the work branch's open PR
    MERGE_PLAN_PR: _EXTERNAL,  # an already merged PR is merged
    CLASSIFY_SIGNALS: _CONTROL,  # reads the PRs' files and the API snapshot from GitHub, never the workspace
    OPEN_CHANGE_SET: _EXTERNAL,  # reads the pushed branch from GitHub
    LABEL_CHANGE_SET: _EXTERNAL,
    UPDATE_CHANGE_SET: _EXTERNAL,
    DESCRIBE_CHANGE_SET: ActivitySpec("workspace", CONTROL_DURATION),  # reads the project's template in its clone
    WRITE_FAILURE_LOGS: ActivitySpec("workspace", CONTROL_DURATION),  # downloads, then a write through the runner each
    WRITE_RESULTS: ActivitySpec("workspace", CONTROL_DURATION),  # reads the API, then writes through the runner
    WRITE_FACT_DOCS: ActivitySpec("workspace", CONTROL_DURATION),  # its own files, written through the runner
    PLACE_ATTACHED: ActivitySpec("workspace", CONTROL_DURATION),  # downloads, then writes through the runner
    PLACE_CHAT_ACCESS: ActivitySpec("workspace", CONTROL_DURATION),  # asks the API, then writes through the runner
    STORE_CHAT_FILES: ActivitySpec("workspace", CONTROL_DURATION),  # reads through the runner, then uploads
    WAIT_FOR_CI: _CONTROL,  # one poll (and the failed jobs' logs once CI is over): no activity is held for the wait
    # each attempt one round of polls over the open PRs; the run passes what is left of its 30 days
    WAIT_FOR_REVIEW: ActivitySpec("control", REVIEW_TIMEOUT, POLL_RETRY, attempt_duration=CONTROL_DURATION),
    MERGE_CHANGE_SET: _EXTERNAL,
    RERUN_CI: _EXTERNAL,  # idempotent: an Actions run already re-run is not re-run again
    RECORD_RUN_STARTED: _CONTROL,
    RECORD_RUN_FINISHED: _CONTROL,
    RECORD_RUN_SLOT: _CONTROL,
    READ_POOL_HOLD: _CONTROL,
    PAUSE_MISCONFIGURED_POOL: _CONTROL,  # a dry run's too: the machine is what lacks something
    RECORD_GATE_OPENED: _CONTROL,
    RECORD_GATE_ANSWERED: _CONTROL,
    RECORD_OUTPUT: _CONTROL,
    RECORD_MESSAGE: _CONTROL,
    RECORD_STEP_OUTCOME: _CONTROL,
    RECORD_STEP_INSTRUCTIONS: _CONTROL,  # replaces the row's list: a retry is harmless
    NOTIFY: _EXTERNAL,
    WRITE_HANDOFF: _EXTERNAL,
    REPORT_STATUS: _EXTERNAL,
    APPLY_PROPOSAL: _EXTERNAL,  # idempotent: a retry finds what an earlier attempt created
    FILE_FOLLOW_UPS: _EXTERNAL,  # idempotent, like `apply_proposal`
    READ_OPEN_TASKS: _CONTROL,  # reads only
    READ_SCORE_TARGETS: _CONTROL,  # reads only
    READ_STARTED_TASKS: _CONTROL,  # reads only
    # a scoring run's own result, which a dry run writes: scores of its project's runs, never GitHub or a person
    RECORD_SCORES: _CONTROL,
    # the run's own bookkeeping, which a dry run writes too: the analysis counts only live runs
    RECORD_EXPOSURE: _CONTROL,
    READ_COMPARISON: _CONTROL,  # reads only
    READ_EXPERIMENT: _CONTROL,  # reads only
    COLLECT_COMMENTS: _CONTROL,
    POST_REPLIES: _EXTERNAL,
    POST_COMMENT: _EXTERNAL,
    REQUEST_REVIEW: _EXTERNAL,
    WAIT_FOR_ANSWER: ActivitySpec("control", ANSWER_TIMEOUT, LONG_WAIT_RETRY),
    APP_SLUG: _CONTROL,
    FIRE_SCHEDULED_TASK: _EXTERNAL,  # one call to the API, with the runner's pool token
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
        msg = f"activity {name!r} has no spec in fact.core.activity_specs.ACTIVITY_SPECS"
        raise UnknownActivityError(msg) from None
