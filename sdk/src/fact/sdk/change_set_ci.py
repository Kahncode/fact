"""
The CI loop of a `ChangeSet` call (`fact.sdk.change_set_flow`): wait for CI, fix it, take the base on a conflict.

- **Base sync only when GitHub says so**: a PR GitHub reports conflicting while CI is awaited takes the base
  (`sync_with_base`: a merge commit, conflicts resolved by a session, then every `Checks` step of the workflow again),
  a push and CI again, at most `max_base_syncs` times per loop.
- **A fix reads CI again**: a fix that committed nothing reads CI on the same head, and a fix during which the branch
  took the base is not counted.
- **A temporary cause re-runs CI**: a fix blocked on a cause outside the change (`fact.sdk.ci_reruns`) re-runs the
  failed jobs once per head commit and CI is read again, with no gate and no fix counted.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import RunEndCause, StepOutcome
    from fact.core.harness_spec import Harness
    from fact.core.review_inputs import ReviewEvent
    from fact.core.types import PRRef, StepResult
    from fact.sdk.base_sync import SYNC_STAGE, unresolved
    from fact.sdk.checks import Checks
    from fact.sdk.ci_logs import write_ci_logs
    from fact.sdk.ci_reruns import Rerun
    from fact.sdk.failures import ci_failure_context
    from fact.sdk.outcomes import needs_human, stage_end
    from fact.sdk.pull_requests import CI_STAGE
    from fact.sdk.review import Review
    from fact.sdk.run_machine import HarnessChooser
    from fact.sdk.stages import declarations
    from fact.sdk.steps import Agent

if TYPE_CHECKING:
    from fact.sdk.change_set_step import ChangeSet
    from fact.sdk.run import Run

# how a CI loop ended: green, a PR conflicting with its base (merge the base), or for a person: out of fixes, CI never
# finished, or a fix that did not pass (`RunEndCause`)
CIOutcome = Literal["passed", "conflict", "out_of_attempts", "timed_out", "not_passed"]


def heads(prs: list[PRRef]) -> dict[tuple[str, int], str]:
    return {(pr.repo, pr.number): pr.head_sha for pr in prs}


async def fix_ci_with_agent(
    change_set: ChangeSet, run: Run, context: str, *, harness: Harness | HarnessChooser | None = None
) -> bool:
    """
    Run a fresh session at the `ci_fix` agent's stage with the failing jobs (the default `ci_fix` slot).

    A question answered after the branch took the base is not resumed (`supersede_on_base_merge`): it asked about CI
    on the old head, so the CI loop pushes and reads CI on the new one instead. A blocked answer naming a temporary
    cause goes to `run.ci_reruns.hand_back`, which re-runs the failed jobs instead of asking (`fact.sdk.ci_reruns`).
    `harness` is the `ChangeSet` call's, over the `ci_fix` agent's own.
    """
    fix = change_set.ci_fix
    if not isinstance(fix, Agent):
        return False
    hand_back = run.ci_reruns.hand_back
    fixed = await fix.session(
        run, context, pr_text=False, supersede_on_base_merge=True, hand_back=hand_back, harness=harness
    )
    return fixed.passed


class ChangeSetCI:
    """
    One call of a `ChangeSet` step on a run: its push and its CI loop, which `ChangeSetFlow` builds on.

    `harness` is the call's (None: each agent's own): every agent session the call starts runs on it.
    """

    def __init__(
        self, step: ChangeSet, run: Run, review: Review | None, harness: Harness | HarnessChooser | None = None
    ) -> None:
        self.step = step
        self.run = run
        self.review = review
        self.harness = harness
        self.reasons: Sequence[str] = ()  # why a person reviews, from classify: told again on every ask
        self.ci_timeout = ""  # what the last wait for CI that timed out said: the checks still running
        self.asks = 0  # the review rounds asked of a person, each its own `prs_ready`
        self.held: Sequence[str] = ()  # the reasons `hold_for_approval` added: replaced by the current ones on an ask
        # approvals of PRs whose CI still waits for a deployment approval: they merge once it settles green
        self.approved: dict[tuple[str, int], ReviewEvent] = {}
        self.undescribed = True  # the change moved since the `redescribe` step last ran; a clean base merge moves none
        self.concerns: list[str] = []  # why a person reviews, from that step: an unmet criterion, or no usable answer
        self.unmet = False  # it found a criterion unmet: the change waits for a person, even under `merge_all`

    async def push(self) -> list[PRRef]:
        """Describe the change set and push it: the `describe` slot, then the `open` slot."""
        description = await self.step.describe_slot(self.step, self.run)
        return await self.step.open_slot(self.step, self.run, description)

    async def ci_loop(self, prs: list[PRRef], max_syncs: int | None = None) -> int:
        """
        Loop CI with fix sessions; return how many base merges it took once green, else end the run.

        A PR conflicting with its base takes the base, at most `max_syncs` times (by default `max_base_syncs`).
        """
        syncs, limit = 0, self.step.max_base_syncs if max_syncs is None else max_syncs
        # only `merge_approved` passes `max_syncs` (what is left of its own limit): the end names the whole limit
        sync_limit = self.step.max_base_syncs if max_syncs is None else self.step.max_approved_syncs
        while True:
            ci = await self.until_ci_green(prs)
            prs = list(self.run.prs)
            if ci == "passed":
                return syncs
            if ci == "conflict" and syncs < limit:
                syncs += 1
                await self.take_base()
                prs = list(self.run.prs)
                continue
            urls = ", ".join(pr.url for pr in prs)
            if ci == "conflict":
                msg = f"still conflicting with the base branch after {syncs} merges: {urls}"
                end = stage_end(self.run, SYNC_STAGE, RunEndCause.OUT_OF_ATTEMPTS, sync_limit)
            else:
                fixes = self.step.max_ci_fixes_on(self.run)
                not_green = f"CI not green after up to {fixes} fix sessions"
                msg = f"{self.ci_timeout if ci == 'timed_out' else not_green}: {urls}"
                end = stage_end(self.run, CI_STAGE, RunEndCause(ci), fixes)
            raise needs_human(msg, end=end)

    async def until_ci_green(self, prs: list[PRRef]) -> CIOutcome:
        """
        Wait for CI on every PR; on failure, a `ci_fix` session gets the failing jobs, then push and wait again.

        Returns `passed`; `conflict` at once when a PR conflicts with its base (GitHub runs no CI on it); or why a
        person is needed: `out_of_attempts` once the fixes are exhausted, `timed_out` when CI never finished, or
        `not_passed` when a fix does not pass.

        CI is always read again after a fix: a fix that committed nothing reads it on the same head (a person may have
        re-run it), counted as a fix used. A fix blocked on a temporary cause whose answer re-ran the failed jobs
        (`fact.sdk.ci_reruns`) is not counted: CI is read again on the same head, the re-run jobs pending until their
        new attempt is listed. A fix during which the branch took the base (its question answered across
        a fresh workspace's catch-up, so the session was superseded rather than resumed on a stale failure) is not
        counted: the merge is pushed and CI read on the new head, and a fresh fix follows if it is red again.
        """
        current = list(prs)
        limit = self.step.max_ci_fixes_on(self.run)
        fixes = 0
        rerun: Rerun | None = None
        while True:
            results = await self._read_ci(current, rerun)
            failed = [(pr, r) for pr, r in results if r.outcome != StepOutcome.PASSED]
            if not failed:
                return "passed"
            if any(r.outputs.get("conflict") for _, r in failed):
                return "conflict"
            if stuck := [r.summary for _, r in failed if r.outputs.get("timed_out")]:
                self.ci_timeout = "; ".join(stuck)
                return "timed_out"  # a fix cannot make a stuck CI finish
            if fixes == limit:
                return "out_of_attempts"
            merges = self.run.base_sync.base_merges
            pushed = await self._fix_ci(failed)
            if (rerun := self.run.ci_reruns.take()) is not None:
                workflow.logger.info("the CI fix found a temporary cause; the failed jobs were re-run")
                continue  # not a fix: CI is read again on the same head
            if pushed is None:
                return "not_passed"
            self.undescribed = self.undescribed or heads(pushed) != heads(current)
            if self.run.base_sync.base_merges > merges:
                workflow.logger.info("the branch took the base during the CI fix; reading CI on the new head")
            else:
                fixes += 1
                if heads(pushed) == heads(current):
                    workflow.logger.info("the CI fix committed nothing; reading CI again on the same head")
            current = pushed

    async def _read_ci(self, prs: list[PRRef], rerun: Rerun | None) -> list[tuple[PRRef, StepResult]]:
        """Wait for CI on each PR; after a re-run, its jobs pending until listed again, and what it gave recorded."""
        again = rerun.result.jobs if rerun is not None else []
        results = [(pr, await self.run.pull_requests.wait_for_ci(pr, rerun_jobs=again)) for pr in prs]
        if rerun is not None:
            await self.run.ci_reruns.settle(rerun, results)
        return results

    async def _fix_ci(self, failed: list[tuple[PRRef, StepResult]]) -> list[PRRef] | None:
        """
        Run the `ci_fix` slot and push what it committed (a base merge included); None if it did not pass.

        The failed jobs' whole logs are written in the workspace first, and their paths named in the slot's context,
        with a word on a re-run already done on this head (`CIRerunSteps.arm`).
        """
        logs = await write_ci_logs(self.run, failed)  # the whole logs, for the session to search
        context = "\n\n".join(p for p in (ci_failure_context(failed, logs), self.run.ci_reruns.arm(failed)) if p)
        if self.step.ci_fix_slot is fix_ci_with_agent:  # the default slot runs on the call's harness
            fixed = await fix_ci_with_agent(self.step, self.run, context, harness=self.harness)
        else:  # a slot of the workflow's picks its own
            fixed = await self.step.ci_fix_slot(self.step, self.run, context)
        if not fixed:
            return None
        return await self.push()

    async def take_base(self) -> None:
        """Merge the base branch (conflicts resolved, then the checks looped again) and push it."""
        synced = await self.run.base_sync.sync_with_base(harness=self.harness)
        if synced == "needs_human":
            raise unresolved(self.run, "conflicts with the base branch still unresolved after the resolve sessions")
        if synced == "resolved":  # an agent changed code: the workflow's checks again
            self.undescribed = True
            for checks in [d for d in declarations(type(self.run.workflow)) if isinstance(d, Checks)]:
                await checks.run_on(self.run, harness=self.harness)
        await self.push()
