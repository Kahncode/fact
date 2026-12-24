"""
The steps that keep the run's branch up to date with its base branch.

`sync_with_base` merges each repository's default branch into the run's branch (a merge commit: the PR is squashed in
the end) and hands conflicts to an agent session, which resolves them and commits the merge. `BaseSyncSteps` is a
component of the run: it uses the run's `input`, `workspace`, `next_attempt`, `human.note_outcome`, `agents.session`
and `activity`.
"""

from typing import TYPE_CHECKING, Literal

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import SYNC_BASE
    from fact.core.enums import RunEndCause, StepOutcome
    from fact.core.git_inputs import SyncBaseInput
    from fact.core.harness_spec import Harness
    from fact.core.types import StepResult
    from fact.sdk.component import Component
    from fact.sdk.outcomes import RunEnded, needs_human, stage_end
    from fact.sdk.run_machine import HarnessChooser

if TYPE_CHECKING:
    from fact.sdk.run import Run

SYNC_STAGE = "sync_base"
RESOLVE_STAGE = "resolve_conflicts"
MAX_RESOLVE_ATTEMPTS = 2
# `up_to_date`: nothing to merge; `merged`: a clean merge commit; `resolved`: an agent resolved conflicts, so the
# change needs its checks again; `needs_human`: the conflicts are still there
BaseSync = Literal["up_to_date", "merged", "resolved", "needs_human"]


def conflict_context(result: StepResult) -> str:
    """Build the text a `resolve_conflicts` session gets: the unmerged paths of each repository."""
    conflicts = result.outputs.get("conflicts")
    if not isinstance(conflicts, dict) or not conflicts:
        return result.summary
    parts = [
        f"### {repo}\n\n" + "\n".join(f"- `{path}`" for path in paths) for repo, paths in sorted(conflicts.items())
    ]
    return "Merging the base branch left these files unmerged:\n\n" + "\n\n".join(parts)


def unresolved(run: Run, summary: str) -> RunEnded:
    """Return the run's end once conflicts stay unresolved after the `resolve_conflicts` sessions."""
    return needs_human(summary, end=stage_end(run, RESOLVE_STAGE, RunEndCause.OUT_OF_ATTEMPTS, MAX_RESOLVE_ATTEMPTS))


class BaseSyncSteps(Component):
    catching_up = False  # `catch_up` is running: its merges are checked for what they changed of setup's inputs
    setup_inputs_changed = False  # a merge during `catch_up` changed a file setup reads (its `outputs.setup_inputs`)
    base_merges = 0  # how many times `catch_up` merged the base: a caller compares it to see the branch moved under it

    async def catch_up(self) -> bool:
        """
        Merge the base into a set up workspace whose resumed branch is behind it; return whether to set it up again.

        A run works on top of the current base, whose setup, prompts and checks may have changed since the branch was
        last pushed. The workspace is set up first, so a `resolve_conflicts` session works in its environment; the
        merge needs setup to run again only when it changed a file setup reads (a manifest, a lockfile, `repo.yaml`
        or a file its commands name), read from the merge itself (`sync_base`'s `outputs.setup_inputs`). Nothing is
        pushed here (the next step that writes does). Conflicts still unresolved after the resolve sessions end the
        run `needs_human`. A merge counts in `base_merges`, so a caller can tell the branch moved under it.
        """
        handle = self.run.handle
        if handle is None or not handle.behind_base:
            return False
        self.catching_up = True
        self.setup_inputs_changed = False
        try:
            synced = await self.sync_with_base()
        finally:
            self.catching_up = False
        if synced == "needs_human":
            msg = "the task branch conflicts with the base branch, still unresolved after the resolve sessions"
            raise unresolved(self.run, msg)
        if synced != "up_to_date":
            self.base_merges += 1
        return synced != "up_to_date" and self.setup_inputs_changed

    async def sync_base(self, stage_id: str = SYNC_STAGE, *, verify_only: bool = False) -> StepResult:
        """
        Merge the default branch into every repository's branch: `passed`, or `failed_checks` on a conflict.

        `outputs.merged` names the repositories that got a merge commit; `outputs.conflicts` maps each conflicting
        repository to its unmerged paths, whose merge is left in progress. The next call commits a merge whose paths
        are all resolved. `verify_only` (after a resolve session) only checks and concludes that merge: a base that
        moved on meanwhile is GitHub's to report, not this step's to chase.
        """
        handle = await self.run.workspace()
        spec = SyncBaseInput(
            run_id=self.run.input.run_id,
            handle=handle,
            repos=self.run.input.repos,
            stage_id=stage_id,
            attempt=self.run.next_attempt(stage_id),
            verify_only=verify_only,
        )
        result = await self.run.activity(SYNC_BASE, spec, StepResult)
        self.run.human.note_outcome(stage_id, spec.attempt, result.outcome)
        if self.catching_up and result.outputs.get("setup_inputs"):
            self.setup_inputs_changed = True
        return result

    async def sync_with_base(
        self,
        fix_prompt: str = RESOLVE_STAGE,
        max_attempts: int = MAX_RESOLVE_ATTEMPTS,
        *,
        stage_id: str = SYNC_STAGE,
        fix_stage: str = RESOLVE_STAGE,
        harness: Harness | HarnessChooser | None = None,
    ) -> BaseSync:
        """
        Merge the base branch; on conflicts, a `fix_stage` session resolves them, then merge again to check.

        `max_attempts` caps the sessions. Returns `up_to_date`, `merged`, `resolved` (run the checks again: an agent
        changed code), or `needs_human` once the sessions are exhausted or one does not pass. Nothing is pushed.
        `harness` is the resolve sessions' (a `ChangeSet` call's); None, the workflow's.
        """
        resolved = False
        for sessions in range(max_attempts + 1):
            result = await self.sync_base(stage_id, verify_only=sessions > 0)
            if result.outcome == StepOutcome.PASSED:
                if resolved:
                    return "resolved"
                return "merged" if result.outputs.get("merged") else "up_to_date"
            if sessions == max_attempts:
                break
            fixed = await self.run.agents.session(
                fix_stage, fix_prompt, context=conflict_context(result), pr_text=False, harness=harness
            )
            if fixed.outcome != StepOutcome.PASSED:
                break
            resolved = True
        return "needs_human"
