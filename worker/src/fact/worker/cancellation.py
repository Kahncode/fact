"""
Why an activity was cancelled, for the step it was running.

Temporal tells an activity it was cancelled by raising `CancelledError` in it, and says why only through
`activity.cancellation_details()`. A person's Stop (the workflow's cancellation, passed on to the running activity) is
`cancel_requested`: the step ended `stopped`, which is not a failure. So is a chat's first turn that starts over with
a message sent before its reply (`fact.sdk.interactive_early`), which nothing here tells from a Stop. Every other
cause (the worker shutting down, a timeout, a pause, a reset, an activity the server no longer knows) leaves the step
`failed_error`, but names its cause.
"""

from dataclasses import asdict, dataclass

from fact.core.enums import StepOutcome
from temporalio import activity

# first match wins: a worker shutdown is checked first, as the agent step's own handling of it is
_CAUSES = (
    ("worker_shutdown", "the worker running it is shutting down"),
    ("timed_out", "it timed out"),
    ("paused", "it was paused"),
    ("reset", "it was reset"),
    ("not_found", "the server no longer knows it"),
)


@dataclass(frozen=True)
class Cancelled:
    outcome: StepOutcome
    message: str  # the cause, in a line
    detail: str  # everything Temporal and the exception said, for the step's log


def cancellation(exc: BaseException | None = None) -> Cancelled:
    """Return the outcome, the cause and all the details for the step of the activity that was just cancelled."""
    details = activity.cancellation_details() if activity.in_activity() else None
    detail = _detail(details, exc)
    if details is None:
        return Cancelled(StepOutcome.FAILED_ERROR, "cancelled: Temporal gave no reason", detail)
    for flag, why in _CAUSES:
        if getattr(details, flag):
            return Cancelled(StepOutcome.FAILED_ERROR, f"cancelled: {why}", detail)
    if details.cancel_requested:
        message = (
            "stopped: the run was stopped (its handoff note says why), or its first turn starts over with a message"
        )
        return Cancelled(StepOutcome.STOPPED, message, detail)
    return Cancelled(StepOutcome.FAILED_ERROR, "cancelled: Temporal gave no reason", detail)


def _detail(details: activity.ActivityCancellationDetails | None, exc: BaseException | None) -> str:
    parts = [
        "cancellation details: " + (", ".join(f"{k}={v}" for k, v in asdict(details).items()) if details else "none")
    ]
    parts.append(f"exception: {exc!r}" if exc is not None else "exception: none")
    if activity.in_activity():
        info = activity.info()
        parts.append(
            f"activity: {info.activity_type} (attempt {info.attempt}), workflow {info.workflow_id}, "
            f"task queue {info.task_queue}"
        )
    return "; ".join(parts)
