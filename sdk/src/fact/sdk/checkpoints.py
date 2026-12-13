"""
Checkpoints, a component of the run: at the end of every step that writes, push the task branches it committed to.

A run's commits live on the remote task branch, never only in its workspace, so a stopped run or a lost workspace
loses none of them (`docs/spec/06-workflow-authoring.md`, Checkpoints). `Agent` and `Script` steps declared `writes`
(the default) call `checkpoint` at their end, whatever their outcome, the `checkpoint` activity pushing each
repository whose branch has commits the run has not pushed. It runs shielded from the run's cancellation: a stop
during the step pushes its commits before the handoff note and the teardown. On a `github` pool it is bound by the
job's time limit like any workspace activity (`GitHubRunnerSteps.within_limit`): one still running at the limit is
cancelled and counts as not pushed.

A checkpoint is only a push: every commit it pushes joins `pushed_heads` (so the run owns it, `fact.sdk.heads`) and
`pushed`, the last commit per repository, which the handoff note names. It records no output and never touches a PR.
It also notes the repositories whose clone holds uncommitted changes (`dirty`), which a long wait's teardown keeps.
Best effort: a failed push is a warning on its step and the run goes on. A push refused as not a fast-forward, the
remote branch holding a commit this run did not push, ends the run `needs_human`, as any taken-over branch does
(`fact.sdk.heads`), as does one fact refused because its
commits hold a secret the runner holds (`CheckpointResult.secret`; the commits stay in the workspace).

A planning run checkpoints in `planning` mode instead (`docs/spec/08-planning.md`, The planner; set by its workflow),
with a paths limit when its session has one (`Interactive(paths=...)`, AI edit's `.fact/**`) but never a read-only one:
it commits what the clones hold and pushes the session's work branch (`fact/<safe key>`) as any run's task branch,
never the default branch, which only the session's commit reaches (`fact.sdk.planning`). A clone whose commit's
merge stopped on a conflict pushes nothing (`conflict`), which stays on the component until the next checkpoint, for
the step's next turn to be told; it never ends the run. A planning run stopped by Discard (the reason `discarded`)
pushes nothing: Discard deletes its work branch.

A step limited to paths (`Agent(paths=...)`) wraps its sessions in `limit_to` and `unlimit`: `limit_to` reads each
clone's head (the `branch_heads` activity; a read-only one also the tree of its files, `worktree_states`), and every checkpoint until `unlimit` (its own, and a long wait's during
it) passes the paths and those heads to the activity. One that finds a path outside them restores the clones to those
heads and pushes nothing (`fact.worker.path_limit`); `unlimit` returns the paths it refused, for the step to end
failed (`refuse_step`: `failed_error`, the paths in its outputs as `outside_paths`). A read-only session (`converse`)
is limited the same way with no path allowed (`limit_to((), read_only=True)`): any commit or any uncommitted or
untracked file is refused.

Every writing step passes `wip` (`wip_message`) to its end checkpoint, which first commits what each clone holds
uncommitted as one commit, then pushes it like any other, secret check included, so no step inherits another's
uncommitted work: a later step limited to paths and refused (`learn`) resets only its own. A step that ended without
passing (`failed_error`, a stop, an interruption) commits it as `wip: <stage> #<attempt> ended <outcome>, uncommitted
work`, so a session that dies mid-work (a usage limit, a crash, a timeout) loses none of its edits; one that passed as
`wip: <stage> #<attempt> passed with uncommitted work`, and `record_changes` gives it a `warning` (its prompt asked it
to commit). Never under a path limit: its refusal and reset win. `wip` keeps, per repository, the last pushed commit
when it is a failed step's such commit, which the handoff note names as unfinished work so the next run checks and
builds on it; a later push there, a passed step's included, drops it.

Every step that writes reads each clone's head as it starts (`heads`, the `branch_heads` activity) and passes them to
its end checkpoint (`StepChangesInput`), which, after any `wip` commit, records what the step's commits changed since
then as the step's `changes.json` artifact (`fact.worker.step_changes`): its Files edited tab, the same for every
harness and for a change made through a shell command. The diff never travels in a payload: the checkpoint returns
the counts and the key (`changes`), and `record_changes` puts them on the step's outputs and row (`changes_ref`). A
step that changed nothing records none; a long wait's checkpoint during the step records nothing.

`CheckpointSteps` uses the run's `input`, `handle`, `workspace`, `activity`, `github_runner`, `checked_out`, `pushed_heads`, `pushed`,
`attempts`, `claim_attempt`, `record` and `human.note_outcome`.
"""

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import BRANCH_HEADS, CHECKPOINT, RECORD_STEP_OUTCOME, WORKTREE_STATES
    from fact.core.enums import StepOutcome
    from fact.core.git_inputs import (
        BranchHeadsInput,
        CheckpointInput,
        CheckpointResult,
        StepChanges,
        StepChangesInput,
    )
    from fact.core.payload_text import limit_text
    from fact.core.step_inputs import StepOutcomeInput
    from fact.core.types import DISCARDED, SUMMARY_MAX_BYTES, StepResult
    from fact.sdk.activities import call_activity
    from fact.sdk.component import Component
    from fact.sdk.outcomes import RunEnded, needs_human

if TYPE_CHECKING:
    from fact.sdk.run import Run

CHECKPOINT_STAGE = "checkpoint"


PASSED_WIP = "passed with uncommitted work"  # the end of a passed step's WIP commit message: not unfinished work


def wip_message(stage_id: str, attempt: int, step: StepResult | None, *, stopped: bool) -> str:
    """
    Return the message of a writing step's WIP commit (`CheckpointSteps.checkpoint`), made only if it left any.

    `step` is None when the step raised instead of returning: `stopped` when the run was stopped, else `interrupted`.
    """
    if step is not None and step.outcome == StepOutcome.PASSED:
        return f"wip: {stage_id} #{attempt} {PASSED_WIP}"
    outcome = str(step.outcome) if step is not None else ("stopped" if stopped else "interrupted")
    return f"wip: {stage_id} #{attempt} ended {outcome}, uncommitted work"


@dataclass
class _Limit:
    """The paths a step may change (none, `read_only`), the clones' heads at its start, and what was refused so far."""

    paths: tuple[str, ...]
    since: dict[str, str]
    read_only: bool = False
    trees: dict[str, str] = field(default_factory=dict)  # read-only: each clone's files at its start
    outer: _Limit | None = None  # the limit this one runs within (a limited step's question answered by `converse`)
    outside: dict[str, list[str]] = field(default_factory=dict)


class CheckpointSteps(Component):
    dirty: list[str] | None = None  # the last checkpoint's repositories with uncommitted changes (None: not read)
    planning: bool = False  # a planning run: commit what the clones hold, push the work branch (`fact/<safe key>`)
    refused: str | None = (
        None  # the last checkpoint's paths outside its step's limit (`Agent(paths=...)`, `converse`), nothing pushed
    )
    conflict: str | None = None  # a commit's merge conflict the last planning checkpoint found, left for the agent
    limit: _Limit | None = None  # the running step's paths (`Agent(paths=...)`, `converse`); None: any path
    changes: StepChanges | None = None  # what the last checkpoint's step changed (`StepChangesInput`); None: nothing
    committed: tuple[str, ...] = ()  # the repositories where the last checkpoint committed its step's uncommitted work

    def __init__(self, run: Run) -> None:
        super().__init__(run)
        # full name -> the last pushed commit, when it is a failed step's uncommitted work (for the handoff note)
        self.wip: dict[str, str] = {}

    async def limit_to(self, paths: tuple[str, ...], *, read_only: bool = False) -> None:
        """
        Limit every checkpoint until `unlimit` to `paths`, restoring the clones' heads of now when one is outside.

        With `read_only` no path is allowed (`paths` must be empty): any change at all is refused. It also reads each
        clone's files as they are (`worktree_states`), so changes another step left uncommitted before it are neither
        counted nor undone. Limits nest: one
        set while another runs (a `converse` answering a limited step's question) replaces it until its `unlimit`.
        """
        if read_only and paths:
            msg = "a read-only limit allows no path"
            raise ValueError(msg)
        if not read_only and not paths:
            msg = "a path limit needs paths, or `read_only` to allow none"
            raise ValueError(msg)
        handle = await self.run.workspace()
        spec = BranchHeadsInput(handle=handle)
        since = await self.run.activity(BRANCH_HEADS, spec, dict)
        trees = await self.run.activity(WORKTREE_STATES, spec, dict) if read_only else {}
        self.limit = _Limit(
            paths=paths,
            since={str(k): str(v) for k, v in since.items()},
            read_only=read_only,
            trees={str(k): str(v) for k, v in trees.items()},
            outer=self.limit,
        )

    async def heads(self) -> dict[str, str]:
        """Return each clone's head now (full name -> SHA): a writing step's start, for its end checkpoint's changes."""
        handle = await self.run.workspace()
        since = await self.run.activity(BRANCH_HEADS, BranchHeadsInput(handle=handle), dict)
        return {str(k): str(v) for k, v in since.items()}

    async def record_changes(self, step: StepResult) -> StepResult:
        """
        Add what the step's end checkpoint found it changed (`changes`) to its outputs, the counts alone, and its row.

        A passed step whose checkpoint committed work it left uncommitted (`committed`) also gets a `warning` saying
        so, after any it had: its prompt asked it to commit. The row (`step_id`, when the activity made one) gets
        those outputs and the artifact's key (`changes_ref`). A step that changed nothing is returned as it is.
        """
        changes = self.changes
        warning = self._uncommitted_warning(step)
        if changes is None and warning is None:
            return step
        outputs = step.outputs | (changes.summary() if changes is not None else {})
        if warning is not None:
            earlier = outputs.get("warning")
            outputs["warning"] = f"{earlier}\n{warning}" if earlier else warning
        step_id = outputs.get("step_id")
        if isinstance(step_id, str):
            recorded = {k: v for k, v in outputs.items() if k != "step_id"}
            spec = StepOutcomeInput(
                run_id=self.run.input.run_id,
                step_id=step_id,
                outputs=recorded,
                changes_ref=changes.ref if changes is not None else None,
            )
            await self.run.record(RECORD_STEP_OUTCOME, spec)
        return step.model_copy(update={"outputs": outputs})

    def _uncommitted_warning(self, step: StepResult) -> str | None:
        """Return the warning of a passed step whose checkpoint committed the work it left uncommitted, else None."""
        if step.outcome != StepOutcome.PASSED or not self.committed:
            return None
        where = ", ".join(self.committed)
        return (
            f"the step passed but left uncommitted work in {where}; fact committed it as `wip: ... {PASSED_WIP}`."
            " A step is asked to commit its own work"
        )

    def unlimit(self) -> dict[str, list[str]]:
        """
        End the limit; return the paths outside it its checkpoints refused (repository -> paths), empty if none.

        The limit it ran within, if any, holds again.
        """
        limit = self.limit
        self.limit = limit.outer if limit is not None else None
        return limit.outside if limit is not None else {}

    async def checkpoint(self, *, wip: str = "", changes: StepChangesInput | None = None) -> bool:
        """
        Push every task branch with commits the run has not pushed; nothing without a checked-out workspace.

        With `wip` (`wip_message`, a writing step's end) it first commits each clone's uncommitted work with that
        message, unless a path limit runs or this is a planning checkpoint, which commits on its own. With `changes`
        (a writing step's end) it records what the step's commits changed since its start, kept in `self.changes`.

        Return whether every commit is pushed now (no workspace counts), so the workspace may go: a planning
        checkpoint that found a merge conflict did not, nor a dry run's, which never pushes. Shielded: a stop arriving
        meanwhile waits for the push, then goes on. A foreign push, or a push refused for a secret, ends the run.
        """
        self.dirty = None
        self.refused = self.conflict = None
        self.changes = None
        self.committed = ()
        if self.run.handle is None or not self.run.checked_out:
            self.dirty = []
            return True
        if self.run.input.dry:  # pushes nothing: its commits stay in the workspace, kept as its result at its end
            return False
        if self.run.github_runner.past_limit():  # the job is gone: its branch keeps what was pushed before
            return False
        if self.planning and workflow.cancellation_reason() == DISCARDED:  # Discard deletes the work branch
            self.dirty = []
            return True
        pushing = asyncio.create_task(self._push(wip, None if self.planning else changes))
        try:
            return await asyncio.shield(pushing)
        except asyncio.CancelledError:
            await pushing  # finish the push, then let the stop go on
            raise

    async def refuse_step(
        self, stage_id: str, step: StepResult, outside: dict[str, list[str]], paths: tuple[str, ...] = ()
    ) -> StepResult:
        """
        End a limited step whose checkpoints refused `outside` (`unlimit`'s) `failed_error`, naming those paths.

        `paths` are the step's allowed paths, none for a read-only session. A step that did not pass keeps its
        outcome. The outputs gain `outside_paths` (repository -> paths), recorded on the step's row when the activity
        created one (`step_id`).
        """
        run = self.run
        listed = "; ".join(f"{name}: {', '.join(changed)}" for name, changed in outside.items())
        if paths:
            summary = f"{stage_id} changed paths outside {', '.join(paths)}, so nothing was pushed: {listed}"
        else:
            summary = f"{stage_id} is read-only but changed the workspace, so it was restored: {listed}"
        outcome = StepOutcome.FAILED_ERROR if step.outcome == StepOutcome.PASSED else step.outcome
        step_id = step.outputs.get("step_id")
        outputs = {k: v for k, v in step.outputs.items() if k != "step_id"} | {"outside_paths": outside}
        corrected = step.model_copy(
            update={"outcome": outcome, "summary": limit_text(summary, SUMMARY_MAX_BYTES), "outputs": outputs}
        )
        workflow.logger.warning("%s", corrected.summary)
        run.human.note_outcome(stage_id, run.attempts(stage_id), outcome)
        if isinstance(step_id, str):  # the activity created the step's row: record the outcome there
            spec = StepOutcomeInput(run_id=run.input.run_id, step_id=step_id, outcome=outcome, outputs=outputs)
            await run.record(RECORD_STEP_OUTCOME, spec)
        return corrected

    def _note_outside(self, outside: dict[str, list[str]]) -> None:
        """Add the paths a checkpoint refused to the running limit's, for `unlimit` to return."""
        if self.limit is None:
            return
        for name, paths in outside.items():
            self.limit.outside[name] = sorted({*self.limit.outside.get(name, []), *paths})

    def _note_wip(self, result: CheckpointResult, *, unfinished: bool) -> None:
        """
        Keep each repository's pushed head that is a failed step's WIP commit (`unfinished`); any other push drops it.

        A passed step's WIP commit is not unfinished work: the handoff note does not name it.
        """
        for name, sha in result.pushed.items():
            if unfinished and result.wip.get(name) == sha:
                self.wip[name] = sha
            else:
                self.wip.pop(name, None)

    async def _push(self, wip: str, changes: StepChangesInput | None) -> bool:
        run = self.run
        handle = run.handle
        if handle is None:
            return True
        attempt = run.attempts(CHECKPOINT_STAGE) + 1  # claimed only once a step is recorded
        # a planning checkpoint takes a paths limit (`Interactive(paths=...)`, AI edit's), never a read-only one
        limit = self.limit if self.limit is not None and not (self.planning and self.limit.read_only) else None
        spec = CheckpointInput(
            run_id=run.input.run_id,
            handle=handle,
            repos=list(run.input.repos),
            pushed_heads=sorted(run.pushed_heads),
            attempt=attempt,
            planning=self.planning,
            allowed_paths=list(limit.paths) if limit is not None else [],
            read_only=limit is not None and limit.read_only,
            since=dict(limit.since) if limit is not None else {},
            since_trees=dict(limit.trees) if limit is not None else {},
            wip=wip if self.limit is None and not self.planning else "",
            changes=changes,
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
        self.changes = result.changes
        self.committed = tuple(result.committed)
        self._note_outside(result.outside)
        run.pushed_heads.update(result.pushed.values())
        run.pushed.update(result.pushed)
        self._note_wip(result, unfinished=not spec.wip.endswith(PASSED_WIP))
        if result.recorded:
            run.claim_attempt(CHECKPOINT_STAGE, attempt)
            outcome = StepOutcome.PASSED
            if result.foreign is not None or result.secret is not None:
                outcome = StepOutcome.NEEDS_HUMAN
            elif result.warning is not None or result.refused is not None or result.conflict is not None:
                outcome = StepOutcome.FAILED_ERROR
            run.human.note_outcome(CHECKPOINT_STAGE, attempt, outcome)
        for problem in (result.warning, result.refused, result.conflict):
            if problem is not None:
                workflow.logger.warning("run %s: %s", spec.run_id, problem)
        _raise_if_ended(result)
        return result.warning is None and result.refused is None and result.conflict is None


def _raise_if_ended(result: CheckpointResult) -> None:
    """End the run `needs_human` after a foreign push, or a push refused for a secret the runner holds."""
    if result.foreign is not None:
        msg = f"a checkpoint found a push this run did not make: {result.foreign}"
        raise needs_human(msg)
    if result.secret is not None:
        msg = f"a checkpoint refused to push a secret: {result.secret}"
        raise needs_human(msg)
