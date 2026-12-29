"""One check of a `Checks` step in one repository, as a step of its stage, and whether the change touches `.fact/`."""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import FACT_DIR_CHANGED, SHELL_STEP
    from fact.core.git_inputs import FactDirChangedInput, StepChangesInput
    from fact.core.step_inputs import Check, ShellStepInput
    from fact.core.types import StepResult, WorkspaceHandle
    from fact.sdk.step_defaults import activity_duration, resolve, timeout_s

if TYPE_CHECKING:
    from fact.sdk.run import Run

FIXES: dict[Check, str] = {"lint": "style: lint fixes"}  # the checks that may change files -> their commit's message


async def shell_step(run: Run, handle: WorkspaceHandle, stage_id: str, repo: str, check: Check) -> StepResult:
    """Run one check (or `setup`) in one repository of the workspace, as a step of `stage_id`."""
    limits = resolve(run.input.step_defaults).shell
    spec = ShellStepInput(
        run_id=run.input.run_id,
        stage_id=stage_id,
        attempt=run.next_attempt(stage_id),
        handle=handle,
        repo=repo,
        check=check,
        timeout_s=timeout_s(limits),
        commit_message=FIXES.get(check, ""),
    )
    result = await run.activity(SHELL_STEP, spec, StepResult, max_duration=activity_duration(limits))
    run.human.note_outcome(stage_id, spec.attempt, result.outcome)
    fixed_from = result.outputs.get("fixed_from")
    if isinstance(fixed_from, str):  # it committed its fixes: push them, and record them as the step's changes
        changes = StepChangesInput(stage_id=stage_id, attempt=spec.attempt, since={repo: fixed_from})
        await run.checkpoints.checkpoint(changes=changes)
        result = await run.checkpoints.record_changes(result)
    return result


async def fact_dir_changed(run: Run, handle: WorkspaceHandle, repo: str) -> bool:
    """Whether the run's change in `repo` touches `.fact/`, so its workflows are checked among the checks."""
    branch = next((r.default_branch for r in run.input.repos if r.full_name == repo), "main")
    spec = FactDirChangedInput(handle=handle, repo=repo, default_branch=branch)
    return await run.activity(FACT_DIR_CHANGED, spec, bool)
