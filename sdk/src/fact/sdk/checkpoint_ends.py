"""What a checkpoint found that ends the run (`fact.sdk.checkpoints`): a push that no retry can make."""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.git_inputs import CheckpointResult
    from fact.sdk.outcomes import folded_end, needs_human, step_failed

if TYPE_CHECKING:
    from fact.sdk.run import Run


def raise_if_ended(run: Run, stage_id: str, result: CheckpointResult) -> None:
    """
    End the run after a push of `stage_id` that no retry can make.

    `needs_human` for a foreign push, or one refused for a secret the runner holds; `failed` for a file over GitHub's
    size limit, so the task starts again from the last pushed commit. A planning run keeps its chat then
    (`fact.sdk.interactive_saves` says it).
    """
    if result.foreign is not None:
        msg = f"a checkpoint found a push this run did not make: {result.foreign}"
        raise needs_human(msg, end=folded_end(run, stage_id))
    if result.secret is not None:
        msg = f"a checkpoint refused to push a secret: {result.secret}"
        raise needs_human(msg, end=folded_end(run, stage_id))
    if result.too_large is not None and not run.checkpoints.planning:
        raise step_failed(run, stage_id, f"a checkpoint could not push: {result.too_large}")
