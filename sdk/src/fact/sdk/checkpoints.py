"""
Checkpoints, a component of the run: at the end of every step that writes, push the task branches it committed to.

A run's commits live on the remote task branch, never only in its workspace, so a stopped run or a lost workspace
loses none of them (`docs/spec/06-workflow-authoring.md`, Checkpoints). `Agent` and `Script` steps declared `writes`
(the default) call `checkpoint` at their end, whatever their outcome, the `checkpoint` activity pushing each
repository whose branch has commits the run has not pushed. It runs shielded from the run's cancellation: a stop
during the step pushes its commits before the handoff note and the teardown. On a `github` pool it is bound by the
job's time limit like any workspace activity (`GitHubRunnerSteps.within_limit`): one still running at the limit is
cancelled and counts as not pushed.

A checkpoint is only a push: every commit it pushes joins `pushed_heads` (so the foreign-head guard accepts it) and
`pushed`, the last commit per repository, which the handoff note names. It records no output and never touches a PR.
It also notes the repositories whose clone holds uncommitted changes (`dirty`), which a long wait's teardown keeps.
Best effort: a failed push is a warning on its step and the run goes on. A push refused as not a fast-forward, the
remote branch holding a commit this run did not push, ends the run `needs_human`.

A planning run checkpoints in `planning` mode instead (`docs/spec/08-planning.md`, The planner; set by its workflow):
its commits land on each repository's default branch, only under the project's planning paths
(`RunInput.planning_paths`, from `planning.direct_paths`). A commit outside them fails the checkpoint step before any
push (`refused`); a rebase conflict pushes nothing and is left in the clone (`conflict`). Both stay on the component
until the next checkpoint, for the step's next turn to be told; neither ends the run.

`CheckpointSteps` uses the run's `input`, `handle`, `github_runner`, `checked_out`, `pushed_heads`, `pushed`,
`attempts`, `claim_attempt` and `human.note_outcome`.
"""

import asyncio

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import CHECKPOINT, CheckpointInput, CheckpointResult
    from fact.core.enums import StepOutcome
    from fact.sdk.activities import call_activity
    from fact.sdk.component import Component
    from fact.sdk.outcomes import RunEnded, needs_human

CHECKPOINT_STAGE = "checkpoint"


class CheckpointSteps(Component):
    dirty: list[str] | None = None  # the last checkpoint's repositories with uncommitted changes (None: not read)
    planning: bool = False  # a planning run: land the commits on the default branch, under the planning paths
    refused: str | None = None  # the last planning checkpoint's commits outside the planning paths, nothing pushed
    conflict: str | None = None  # the last planning checkpoint's rebase conflict, left for the agent to resolve

    async def checkpoint(self) -> bool:
        """
        Push every task branch with commits the run has not pushed; nothing without a checked-out workspace.

        Return whether every commit is pushed now (no workspace counts), so the workspace may go: a planning
        checkpoint that refused or stopped on a conflict did not. Shielded: a stop arriving meanwhile waits for the
        push, then goes on. A foreign push ends the run.
        """
        self.dirty = None
        self.refused = self.conflict = None
        if self.run.handle is None or not self.run.checked_out:
            self.dirty = []
            return True
        if self.run.github_runner.past_limit():  # the job is gone: its branch keeps what was pushed before
            return False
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
            planning=self.planning,
            planning_paths=list(run.input.planning_paths) if self.planning else [],
        )
        # Not `run.activity`, as a stopped run checkpoints too; still bound by a GitHub runner job's limit.
        call = call_activity(CHECKPOINT, spec, CheckpointResult, handle=handle)
        try:
            result = await run.github_runner.within_limit(CHECKPOINT, call)
        except ActivityError as exc:
            run.claim_attempt(CHECKPOINT_STAGE, attempt)  # its step, if it got one, recorded the error
            workflow.logger.warning("checkpoint failed for run %s; the run goes on: %s", spec.run_id, exc.cause or exc)
            return False
        except RunEnded:  # cancelled at the job's limit: not pushed, and the run's next step ends it
            run.claim_attempt(CHECKPOINT_STAGE, attempt)
            workflow.logger.warning("checkpoint of run %s cancelled at its GitHub runner job's limit", spec.run_id)
            return False
        self.dirty = list(result.dirty)
        self.refused, self.conflict = result.refused, result.conflict
        run.pushed_heads.update(result.pushed.values())
        run.pushed.update(result.pushed)
        if result.recorded:
            run.claim_attempt(CHECKPOINT_STAGE, attempt)
            outcome = StepOutcome.PASSED
            if result.foreign is not None:
                outcome = StepOutcome.NEEDS_HUMAN
            elif result.warning is not None or result.refused is not None or result.conflict is not None:
                outcome = StepOutcome.FAILED_ERROR
            run.human.note_outcome(CHECKPOINT_STAGE, attempt, outcome)
        for problem in (result.warning, result.refused, result.conflict):
            if problem is not None:
                workflow.logger.warning("run %s: %s", spec.run_id, problem)
        if result.foreign is not None:
            msg = f"a checkpoint found a push this run did not make: {result.foreign}"
            raise needs_human(msg)
        return result.warning is None and result.refused is None and result.conflict is None
