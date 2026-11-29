"""
The path `ChangeSet` (`fact.sdk.change_set_step`) runs, with the framework's opinions built in.

Open the PRs (`describe`, then `open`), loop CI with `ci_fix` sessions, then merge or wait for review:

- **Base sync only when GitHub says so**: a PR GitHub reports conflicting while CI is awaited, or a merge refused as
  out of date, takes the base (`sync_with_base`: a merge commit, conflicts resolved by a session, then every `Checks`
  step of the workflow again), a push and CI again, at most `max_base_syncs` times per loop.
- **The head-SHA guard**: a PR merges only at the head CI passed on; a push on the way needs CI (and, for an approved
  PR, a new approval) again.
- **Merge or wait**: with `on_green="merge"`, a change set classified `auto_merge` in a project whose `auto_merge` is
  on is merged (`merge` slot); otherwise its PRs are relabelled `fact:needs-review` with why, `prs_ready` is sent, and
  each PR follows GitHub's review flow (`until_reviewed`): an approval merges it once CI is green on its head, a review
  requesting changes gets a `review_reply` session, whose `implement` runs the workflow's `rework` and loops CI again,
  then review is asked again.

A loop out of attempts ends the run `needs_human` with the PRs open, with no gate.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import ReviewEvent
    from fact.core.classification import Classification
    from fact.core.enums import StepOutcome
    from fact.core.types import CHANGE_SET_KEY, PRRef, RunOutput, StepResult
    from fact.sdk.checks import Checks
    from fact.sdk.failures import ci_failure_context
    from fact.sdk.outcomes import RunEnded, needs_human, step_ended
    from fact.sdk.review import Review
    from fact.sdk.review_wait import REVIEW_REPLY_STAGE, rework_context
    from fact.sdk.stages import declarations

if TYPE_CHECKING:
    from fact.sdk.change_set_step import ChangeSet
    from fact.sdk.run import Run

# how a CI loop ended: green, a PR conflicting with its base (merge the base), or out of fixes
CIOutcome = Literal["passed", "conflict", "needs_human"]
MAX_BASE_SYNCS = 2  # merges of the base per loop (a conflicting PR, a merge refused as out of date) before a person
AUTO_MERGE_OFF = "auto-merge is off for this project"
MERGE_REFUSED = "GitHub refused the merge (such as branch protection requiring an approval, or CI not green)"


def heads(prs: list[PRRef]) -> dict[tuple[str, int], str]:
    return {(pr.repo, pr.number): pr.head_sha for pr in prs}


class ChangeSetFlow:
    """One call of a `ChangeSet` step on a run."""

    def __init__(self, step: ChangeSet, run: Run, review: Review | None) -> None:
        self.step = step
        self.run = run
        self.review = review

    async def ship(self) -> RunOutput:
        """Open the change set, loop CI, then merge or wait for review; return the change set output."""
        run = self.run
        await run.tasks.mark_done()
        prs = await self.push()
        await run.tasks.report("prs_opened", prs=prs)
        await self.ci_loop(prs)
        if self.step.on_green == "merge":
            await self.merge_or_review(await run.classifier.classify(run.prs, self.review))
        else:
            await self.until_closed(list(run.prs), reasons=())
        return run.outputs[CHANGE_SET_KEY]

    async def push(self) -> list[PRRef]:
        """Describe the change set and push it: the `describe` slot, then the `open` slot."""
        description = await self.step.describe_slot(self.step, self.run)
        return await self.step.open_slot(self.step, self.run, description)

    async def ci_loop(self, prs: list[PRRef]) -> None:
        """Loop CI with fix sessions (a conflicting PR takes the base); return once green, else end the run."""
        syncs = 0
        while True:
            ci = await self.until_ci_green(prs)
            prs = list(self.run.prs)
            if ci == "passed":
                return
            if ci == "conflict" and syncs < self.step.max_base_syncs:
                syncs += 1
                await self.take_base()
                prs = list(self.run.prs)
                continue
            urls = ", ".join(pr.url for pr in prs)
            msg = f"CI not green after up to {self.step.max_ci_fixes_on(self.run)} fix sessions: {urls}"
            if ci == "conflict":
                msg = f"still conflicting with the base branch after {syncs} merges: {urls}"
            raise needs_human(msg)

    async def until_ci_green(self, prs: list[PRRef]) -> CIOutcome:
        """
        Wait for CI on every PR; on failure, a `ci_fix` session gets the failing jobs, then push and wait again.

        Returns `passed`; `conflict` at once when a PR conflicts with its base (GitHub runs no CI on it); or
        `needs_human` once the fixes are exhausted, a fix does not pass or commits nothing, or CI never finished.
        """
        current = list(prs)
        limit = self.step.max_ci_fixes_on(self.run)
        for fixes in range(limit + 1):
            results = [(pr, await self.run.pull_requests.wait_for_ci(pr)) for pr in current]
            failed = [(pr, r) for pr, r in results if r.outcome != StepOutcome.PASSED]
            if not failed:
                return "passed"
            if any(r.outputs.get("conflict") for _, r in failed):
                return "conflict"
            if fixes == limit or any(r.outputs.get("timed_out") for _, r in failed):
                break  # a fix cannot make a stuck CI finish
            pushed = await self._fix_ci(failed)
            if pushed is None:
                break
            if [pr.head_sha for pr in pushed] == [pr.head_sha for pr in current]:
                workflow.logger.warning("the CI fix committed nothing; CI would fail the same way")
                break
            current = pushed
        return "needs_human"

    async def _fix_ci(self, failed: list[tuple[PRRef, StepResult]]) -> list[PRRef] | None:
        """Run the `ci_fix` slot and push what it committed; None if it did not pass."""
        if not await self.step.ci_fix_slot(self.step, self.run, ci_failure_context(failed)):
            return None
        return await self.push()

    async def take_base(self) -> None:
        """Merge the base branch (conflicts resolved, then the checks looped again) and push it."""
        synced = await self.run.base_sync.sync_with_base()
        if synced == "needs_human":
            msg = "conflicts with the base branch still unresolved after the resolve sessions"
            raise needs_human(msg)
        if synced == "resolved":  # an agent changed code: the workflow's checks again
            for checks in [d for d in declarations(type(self.run.workflow)) if isinstance(d, Checks)]:
                await checks.run_on(self.run)
        await self.push()

    async def merge_or_review(self, classification: Classification) -> None:
        """
        CI is green: merge a change set routed `auto_merge`, else relabel it, tell a person and wait for the PRs.

        A merge GitHub refuses as out of date takes the base and CI again, at most `max_base_syncs` times, and
        classifies again if that moved a PR's head; any other refusal goes to a person.
        """
        run, syncs, prs = self.run, 0, list(self.run.prs)
        if classification.route == "auto_merge" and not run.input.auto_merge:
            classification = await run.classifier.route_to_review(prs, classification, AUTO_MERGE_OFF)
        while classification.route == "auto_merge":
            merged = await self.step.merge_slot(self.step, run, prs)
            if merged == "merged":
                return
            if merged != "out_of_date" or syncs == self.step.max_base_syncs:
                reason = MERGE_REFUSED if merged == "refused" else f"still out of date after {syncs} base merges"
                classification = await run.classifier.route_to_review(prs, classification, reason)
                break
            syncs += 1
            await self.take_base()
            await self.ci_loop(list(run.prs))
            if heads(run.prs) != heads(prs):  # the merge, a resolution or a CI fix changed what would merge
                classification = await run.classifier.classify(run.prs, self.review)
            prs = list(run.prs)
        await self.until_closed(prs, reasons=classification.reasons)

    async def until_closed(self, prs: list[PRRef], reasons: Sequence[str]) -> None:
        """Tell a person the PRs are ready, and follow their review until every PR is merged or closed."""
        await self.run.human.notify_prs_ready(prs, reasons=reasons)
        await self.run.reviews.until_reviewed(prs, self.on_review)

    async def on_review(self, event: ReviewEvent) -> None:
        """Merge an approved PR alone once CI is green on its head; a review requesting changes gets a round."""
        if event.kind != "approved":
            await self.review_round(event)
            return
        pushed = heads(self.run.prs)
        await self.ci_loop([event.pr])
        if heads(self.run.prs) != pushed:
            return  # a CI fix moved the head: the approval was for another commit
        merged = await self.step.merge_slot(self.step, self.run, [event.pr])
        if merged == "out_of_date":  # take the base and CI; the new head needs a new approval
            await self.take_base()
            await self.ci_loop(list(self.run.prs))
        elif merged == "refused":
            await self.run.reviews.notify_merge_refused(event)

    async def review_round(self, event: ReviewEvent) -> None:
        """Reply to a review requesting changes, rework the change if the session says so, and ask for a review."""
        run = self.run
        reply = await run.reviews.review_reply(event)
        if reply.answer is None:
            raise RunEnded(step_ended(REVIEW_REPLY_STAGE, reply.step))
        if reply.decision == "implement":
            self.review = await run.workflow.rework(rework_context(event, reply)) or self.review
            if self.review is not None:
                run.criteria = list(self.review.criteria)
            await self.push()
            await self.ci_loop(list(run.prs))
        await run.reviews.request_review(event.pr, [event.reviewer])
