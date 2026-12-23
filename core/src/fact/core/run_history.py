"""What a task's past runs say of its next start (`run_history_hold`): one in progress, or the failure cap reached."""

from collections.abc import Sequence

from fact.core.enums import RunOutcome, RunStatus, RunTrigger
from fact.core.scheduler import Hold
from pydantic import BaseModel, ConfigDict


class RunRecord(BaseModel):
    """One counted run of a task, for `run_history_hold`."""

    model_config = ConfigDict(frozen=True)

    status: RunStatus
    outcome: RunOutcome | None = None
    trigger: RunTrigger = RunTrigger.MANUAL
    run_id: str = ""
    code_error: bool = False  # its workflow's code raised an error (`RunEndCause.CODE_ERROR`): says nothing of the task


# the triggers no person starts: their failures add up
UNATTENDED = (RunTrigger.SCHEDULER, RunTrigger.SCORE, RunTrigger.RESTART)


def newest_counted(newest_first: Sequence[RunRecord]) -> RunRecord | None:
    """Return the newest run the failure count counts: the one whose hold a person releases."""
    return next((record for record in newest_first if not record.code_error), None)


def run_history_hold(newest_first: Sequence[RunRecord], max_failed: int) -> tuple[bool, int, Hold | None]:
    """
    `(offered, failed_runs, hold)` for a task with these runs.

    Not offered: a run is in progress. A run end the scheduler does not retry holds the task by its `fact:needs-human`
    label, which such run ends add, so the history holds nothing but the failure count. A task whose last runs failed
    is offered again, held by FAILURE_CAP once `max_failed` failed in a row; the count stops at the newest run that did
    not fail and at the newest run a person started, so Run now resets it (a scheduled run, a restart or a scoring run is no one's).
    A run an error of its workflow's code ended is passed over: it neither counts nor stops the count.
    """
    if any(record.status != RunStatus.FINISHED for record in newest_first):
        return False, 0, None
    failed = 0
    for record in newest_first:
        if record.code_error:
            continue
        if record.outcome != RunOutcome.FAILED:
            break
        failed += 1
        if record.trigger not in UNATTENDED:  # a person started it
            break
    return True, failed, Hold.FAILURE_CAP if failed >= max_failed else None
