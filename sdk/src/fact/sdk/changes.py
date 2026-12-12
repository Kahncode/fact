"""
Whether the run has a change: the framework's own test, which the steps that handle a change make before they run.

A run has a change when a repository of its workspace holds a commit not on the base its PR would use
(`origin/<default branch>`; a branch resumed from an earlier run that already holds commits counts) or an uncommitted
or untracked file: the `workspace_changed` workspace activity reads it, as workflow code never reads git itself. A run
without one (a design or an investigation, whose deliverable is a follow-up) skips every step that checks, reviews or
ships a change: `Checks`, `ChangeSet` (no push, no remote branch, no PR, no CI, classify, merge or review wait) and
each `Agent(needs_change=True)`. A skipped step is not recorded: the run page shows a stage that never ran, once the
run went past it, as skipped. A project workflow needs no condition of its own.

Once the run has a change it keeps it (the answer is kept on the run, so a later step asks no more); until then each
step asks again, so a change made between two steps is seen.
"""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import WORKSPACE_CHANGED
    from fact.core.activity_inputs import WorkspaceChangedInput

if TYPE_CHECKING:
    from fact.sdk.run import Run


async def has_change(run: Run) -> bool:
    """Return whether the run has a change in any repository of its workspace (module docstring)."""
    if run.changed:
        return True
    handle = await run.workspace()
    spec = WorkspaceChangedInput(handle=handle, repos=list(run.input.repos))
    run.changed = await run.activity(WORKSPACE_CHANGED, spec, bool)
    return run.changed


async def skips_without_change(run: Run, stage_id: str) -> bool:
    """Return True, after logging it, when the step at `stage_id` must not run because the run has no change."""
    if await has_change(run):
        return False
    workflow.logger.info("%s skipped: run %s has no change", stage_id, run.input.run_id)
    return True
