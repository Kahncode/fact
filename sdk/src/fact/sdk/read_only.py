"""Run an agent session that may change nothing: one that did is refused, its clones restored (`fact.sdk.path_limits`)."""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.harness_spec import Harness
    from fact.core.types import StepResult
    from fact.sdk.run_machine import HarnessChooser

if TYPE_CHECKING:
    from fact.sdk.run import Run


async def read_only_session(
    run: Run, stage_id: str, prompt: str, context: str, harness: Harness | HarnessChooser | None = None
) -> StepResult:
    """
    Run the session under the path limit with no path allowed; one that changed anything ends `failed_error`.

    It never asks a person, and its title and summary are not taken for the PR's.
    """
    checkpoints = run.checkpoints
    outside: dict[str, list[str]] = {}
    await checkpoints.limit_to((), read_only=True)
    try:
        step = await run.agents.session(stage_id, prompt, context, pr_text=False, ask=False, harness=harness)
    finally:
        try:
            await checkpoints.checkpoint()
        finally:
            outside = checkpoints.unlimit()
    if outside:
        return await checkpoints.refuse_step(stage_id, step, outside)
    return step
