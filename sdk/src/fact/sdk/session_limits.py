"""
An agent session its step's time or turn limit stopped: committed, then resumed by the same `agent` call.

The worker stops the session at the limit and decides, as the step ends, whether it goes on: while its last stretch
changed the workspace, at most `max_continuations` times (`fact.worker.step_limits`); the step's `outputs.limit` says
which. Here the work so far is committed and pushed by a checkpoint, and the session gets a note saying so. Each stretch
is a new attempt of the stage with the step's whole limits, and none counts as a retry or a failure
(`docs/spec/observability.md`, A limit pauses an agent session).
"""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.step_limits import LimitReached
    from fact.core.types import StepResult
    from fact.sdk.checkpoints import wip_message

if TYPE_CHECKING:
    from fact.sdk.run import Run


async def commit_at_limit(run: Run, stage_id: str, result: StepResult, limit: LimitReached, *, writes: bool) -> str:
    """
    Checkpoint a writing session's work at its limit and return the note it is resumed with.

    A step limited to paths commits only those, as before a long wait. A read-only session's work is never committed:
    its own end judges what it changed.
    """
    checkpoints = run.checkpoints
    allowed = checkpoints.limit
    committed = writes and not (allowed is not None and allowed.read_only)
    if committed:
        wip = wip_message(stage_id, run.attempts(stage_id), result, stopped=False)
        await checkpoints.checkpoint(wip=wip, before_wait=allowed is not None)
    workflow.logger.info("%s: %s", stage_id, limit.note)
    work = " Your work so far is committed." if committed else ""
    return (
        f"it reached this step's limit of {limit.value}.{work} Go on from where you are: you have {limit.value} more."
    )
