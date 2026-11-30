"""
Checkpoints, a component of the run: at the end of every step that writes, push the task branches it committed to.

A run's commits live on the remote task branch, never only in its workspace, so a stopped run or a lost workspace
loses none of them (`docs/spec/06-workflow-authoring.md`, Checkpoints). `Agent` and `Script` steps declared `writes`
(the default) call `checkpoint` at their end, whatever their outcome, the `checkpoint` activity pushing each
repository whose branch has commits the run has not pushed. It runs shielded from the run's cancellation: a stop
during the step pushes its commits before the handoff note and the teardown.

A checkpoint is only a push: every commit it pushes joins `pushed_heads` (so the foreign-head guard accepts it) and
`pushed`, the last commit per repository, which the handoff note names. It records no output and never touches a PR.
It also notes the repositories whose clone holds uncommitted changes (`dirty`), which a long wait's teardown keeps.
Best effort: a failed push is a warning on its step and the run goes on. A push refused as not a fast-forward, the
remote branch holding a commit this run did not push, ends the run `needs_human`.

`CheckpointSteps` uses the run's `input`, `handle`, `checked_out`, `pushed_heads`, `pushed`, `attempts`,
`claim_attempt` and `human.note_outcome`.
"""

import asyncio

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import CHECKPOINT, CheckpointInput, CheckpointResult
    from fact.core.enums import StepOutcome
    from fact.sdk.activities import call_activity
    from fact.sdk.component import Component
    from fact.sdk.outcomes import needs_human

CHECKPOINT_STAGE = "checkpoint"


class CheckpointSteps(Component):
    dirty: list[str] | None = None  # the last checkpoint's repositories with uncommitted changes (None: not read)

    async def checkpoint(self) -> bool:
        """
        Push every task branch with commits the run has not pushed; nothing without a checked-out workspace.

        Return whether every commit is pushed now (no workspace counts), so the workspace may go. Shielded: a stop
        arriving meanwhile waits for the push, then goes on. A foreign push ends the run.
        """
        self.dirty = None
        if self.run.handle is None or not self.run.checked_out:
            self.dirty = []
            return True
        pushing = asyncio.create_task(self._push())
        try:
            return await asyncio.shield(pushing)
        except asyncio.CancelledError:
            await pushing  # finish the push, then let the stop go on
            raise

    async def _push(self) -> bool:
        run = self.run
        handle = run.handle
        if handle is None:
            return True
        attempt = run.attempts(CHECKPOINT_STAGE) + 1  # claimed only once a step is recorded
        spec = CheckpointInput(
            run_id=run.input.run_id,
            handle=handle,
            repos=list(run.input.repos),
            pushed_heads=sorted(run.pushed_heads),
            attempt=attempt,
        )
        try:  # not `run.activity`: a stopped run checkpoints too
            result = await call_activity(CHECKPOINT, spec, CheckpointResult, handle=handle)
        except ActivityError as exc:
            run.claim_attempt(CHECKPOINT_STAGE, attempt)  # its step, if it got one, recorded the error
            workflow.logger.warning("checkpoint failed for run %s; the run goes on: %s", spec.run_id, exc.cause or exc)
            return False
        self.dirty = list(result.dirty)
        run.pushed_heads.update(result.pushed.values())
        run.pushed.update(result.pushed)
        if result.recorded:
            run.claim_attempt(CHECKPOINT_STAGE, attempt)
            outcome = StepOutcome.PASSED
            if result.foreign is not None:
                outcome = StepOutcome.NEEDS_HUMAN
            elif result.warning is not None:
                outcome = StepOutcome.FAILED_ERROR
            run.human.note_outcome(CHECKPOINT_STAGE, attempt, outcome)
        if result.warning is not None:
            workflow.logger.warning("run %s: %s", spec.run_id, result.warning)
        if result.foreign is not None:
            msg = f"a checkpoint found a push this run did not make: {result.foreign}"
            raise needs_human(msg)
        return result.warning is None
