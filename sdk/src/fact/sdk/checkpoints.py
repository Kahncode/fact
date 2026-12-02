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

A step limited to paths (`Agent(paths=...)`) wraps its sessions in `limit_to` and `unlimit`: `limit_to` reads each
clone's head (the `branch_heads` activity), and every checkpoint until `unlimit` (its own, and a long wait's during
it) passes the paths and those heads to the activity. One that finds a path outside them restores the clones to those
heads and pushes nothing (`fact.worker.path_limit`); `unlimit` returns the paths it refused, for the step to end
failed.

`CheckpointSteps` uses the run's `input`, `handle`, `workspace`, `activity`, `github_runner`, `checked_out`, `pushed_heads`, `pushed`,
`attempts`, `claim_attempt` and `human.note_outcome`.
"""

import asyncio
from dataclasses import dataclass, field

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        BRANCH_HEADS,
        CHECKPOINT,
        BranchHeadsInput,
        CheckpointInput,
        CheckpointResult,
    )
    from fact.core.enums import StepOutcome
    from fact.sdk.activities import call_activity
    from fact.sdk.component import Component
    from fact.sdk.outcomes import RunEnded, needs_human

CHECKPOINT_STAGE = "checkpoint"


@dataclass
class _Limit:
    """The paths a step may change, the clones' heads at its start, and what its checkpoints refused so far."""

    paths: tuple[str, ...]
    since: dict[str, str]
    outside: dict[str, list[str]] = field(default_factory=dict)


class CheckpointSteps(Component):
    dirty: list[str] | None = None  # the last checkpoint's repositories with uncommitted changes (None: not read)
    planning: bool = False  # a planning run: land the commits on the default branch, under the planning paths
    refused: str | None = None  # the last planning checkpoint's commits outside the planning paths, nothing pushed
    conflict: str | None = None  # the last planning checkpoint's rebase conflict, left for the agent to resolve
    limit: _Limit | None = None  # the running step's paths (`Agent(paths=...)`); None: any path

    async def limit_to(self, paths: tuple[str, ...]) -> None:
        """Limit every checkpoint until `unlimit` to `paths`, restoring the clones' heads of now when one is outside."""
        handle = await self.run.workspace()
        since = await self.run.activity(BRANCH_HEADS, BranchHeadsInput(handle=handle), dict)
        self.limit = _Limit(paths=paths, since={str(k): str(v) for k, v in since.items()})

    def unlimit(self) -> dict[str, list[str]]:
        """End the limit; return the paths outside it its checkpoints refused (repository -> paths), empty if none."""
        limit, self.limit = self.limit, None
        return limit.outside if limit is not None else {}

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

    def _note_outside(self, outside: dict[str, list[str]]) -> None:
        """Add the paths a checkpoint refused to the running limit's, for `unlimit` to return."""
        if self.limit is None:
            return
        for name, paths in outside.items():
            self.limit.outside[name] = sorted({*self.limit.outside.get(name, []), *paths})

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
            allowed_paths=list(self.limit.paths) if self.limit is not None and not self.planning else [],
            since=dict(self.limit.since) if self.limit is not None and not self.planning else {},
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
        self._note_outside(result.outside)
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
