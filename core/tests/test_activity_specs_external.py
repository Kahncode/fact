"""
Every activity with an effect outside its run declares it (`ActivitySpec.external`), so a dry run never calls it.

Both lists are kept by hand, beside `ACTIVITY_SPECS`: a new activity fails here until it is put in one of them, so an
activity that pushes, writes GitHub or the tracker, or tells a person is never added without `external=True`.
"""

from fact.core import activity_contract as names
from fact.core.activity_specs import ACTIVITY_SPECS

# pushes, PRs, comments, labels, merges, task writes, notifications, the handoff note, follow-ups,
# planning writes, and the factory's own writes of a project or a fire
EXTERNAL = {
    names.PUSH_BRANCH,
    names.CHECKPOINT,
    names.LAND_PLAN,
    names.OPEN_PLAN_PR,
    names.MERGE_PLAN_PR,
    names.OPEN_CHANGE_SET,
    names.LABEL_CHANGE_SET,
    names.UPDATE_CHANGE_SET,
    names.MERGE_CHANGE_SET,
    names.RERUN_CI,  # starts CI jobs again on GitHub
    names.NOTIFY,
    names.WRITE_HANDOFF,
    names.REPORT_STATUS,
    names.APPLY_PROPOSAL,
    names.FILE_FOLLOW_UPS,
    names.POST_REPLIES,
    names.POST_COMMENT,
    names.REQUEST_REVIEW,
    names.FIRE_SCHEDULED_TASK,
}
# the run's own workspace and bookkeeping, and reads (GitHub's included); the GitHub runner's dispatch and cancel are
# the run's own runner, not its work
INSIDE = {
    names.PREPARE_WORKSPACE,
    names.TEARDOWN_WORKSPACE,
    names.PREPARE_CHAT,  # a chat's session prepared ahead of its run, and removed when not taken
    names.PREPARE_AGENT,
    names.DISCARD_PREPARED,
    names.SAVE_SESSION,
    names.RESTORE_SESSION,
    names.AGENT_STEP,
    names.HAS_SECRET,  # reads the machine only
    names.CAN_USE_HARNESS,
    names.DELIVER_STEERING,
    names.STEERING_DELIVERED,
    names.SHELL_STEP,
    names.FACT_DIR_CHANGED,
    names.SCRIPT_STEP,
    names.SYNC_BASE,
    names.BRANCH_HEADS,
    names.WORKTREE_STATES,
    names.WORKSPACE_CHANGED,
    names.STORE_RESULT,
    names.CHECKOUT_RESULT,
    names.READ_SCORE_TARGETS,
    names.PAUSE_MISCONFIGURED_POOL,  # its machine's state, as true for a dry run: unpaused, it would meet the error again
    names.RECORD_SCORES,  # the scoring run's own result: scores of its project's runs
    names.RECORD_EXPOSURE,  # the run's own bookkeeping: that it reached an experiment's branch
    names.READ_COMPARISON,
    names.READ_EXPERIMENT,
    names.CLASSIFY_SIGNALS,
    names.DESCRIBE_CHANGE_SET,
    names.WRITE_FAILURE_LOGS,
    names.WRITE_RESULTS,
    names.WRITE_FACT_DOCS,
    names.PLACE_ATTACHED,
    names.PLACE_CHAT_ACCESS,
    names.STORE_CHAT_FILES,
    names.WAIT_FOR_CI,
    names.WAIT_FOR_REVIEW,
    names.RECORD_RUN_STARTED,
    names.RECORD_RUN_FINISHED,
    names.RECORD_RUN_SLOT,
    names.READ_POOL_HOLD,
    names.RECORD_GATE_OPENED,
    names.RECORD_GATE_ANSWERED,
    names.RECORD_OUTPUT,
    names.RECORD_MESSAGE,
    names.RECORD_STEP_OUTCOME,
    names.RECORD_STEP_INSTRUCTIONS,
    names.READ_OPEN_TASKS,
    names.READ_STARTED_TASKS,
    names.COLLECT_COMMENTS,
    names.WAIT_FOR_ANSWER,
    names.APP_SLUG,
    names.DISPATCH_GITHUB_RUNNER,
    names.CANCEL_GITHUB_RUNNER,
}


def test_every_activity_is_listed_once() -> None:
    assert not EXTERNAL & INSIDE
    assert set(ACTIVITY_SPECS) == EXTERNAL | INSIDE


def test_external_activities_declare_it() -> None:
    assert {name for name, spec in ACTIVITY_SPECS.items() if spec.external} == EXTERNAL
