"""
Standard: from a task to a PR, then through review to the merge (`docs/spec/07-reference-workflow.md`).

An optional `approve_plan` gate; implement (the workspace is prepared and set up for it); loop lint and test with fix
sessions;
review against the acceptance criteria, `address_review` if it asks for changes; `learn`; open the PR; loop CI with
`fix_ci` sessions, merging the base only when GitHub says the PR conflicts or is out of date. Once CI is green,
`classify`: a change set routed `auto_merge` in a project whose `auto_merge` is on is merged by fact, and the run ends
`merged` with no notification. Otherwise the PRs are labelled `fact:needs-review`, `prs_ready` is sent and each PR
follows GitHub's review flow (`until_reviewed`): an approval on its head merges it once CI is green there, whatever
`auto_merge` says (a push on the way needs a new approval); a review requesting changes gets a `review_reply` session
whose replies fact posts, and whose `implement` runs the chain again from implement on the same PR (never classified
again) while `reply` changes nothing; then the reviewer is asked again. The run ends once every PR is merged or
closed: it ends `succeeded`, its change set output `merged` if all were merged, else `closed`. Checks out of fixes
ask a person at the `needs_human` gate (approve tries again, reject ends the run `needs_human`); base sync and CI out
of attempts end the run `needs_human`, with no gate. An agent that is blocked with a `question` asks it on the task
(`fact.sdk.asking`): a person's answer resumes it, and one who stops it ends the run `needs_human`, like an agent
blocked without a question; one that errors ends it `failed`. Every agent step but `learn` is required: one that does
not pass ends the run (`fact.sdk.steps`); a `learn` that does not pass keeps the earlier PR text. The framework runs the lifecycle around `steps()`: the start and end, task
reporting, stop, teardown, the run-end notifications and the cost comment (`fact.sdk.lifecycle`).
"""

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.classification import Classification
    from fact.sdk import Agent, Checks, Stage, Workflow
    from fact.sdk import workflow as fact_workflow
    from fact.sdk.library_stages import change_set_stages
    from fact.sdk.outcomes import step_ended
    from fact.sdk.review import Review, review_context
    from fact.sdk.review_wait import REVIEW_REPLY_STAGE, rework_context
    from fact.sdk.types import (
        GateDecision,
        PRRef,
        ReviewEvent,
        RunOutcome,
        RunResult,
        StepKind,
    )

MAX_FIX_ATTEMPTS = 3
MAX_CI_FIX_ATTEMPTS = 2
AUTO_MERGE_OFF = "auto-merge is off for this project"
MERGE_REFUSED = "GitHub refused the merge (such as branch protection requiring an approval, or CI not green)"
MAX_BASE_SYNCS = 2  # merges of the base per loop (a conflicting PR, a merge refused as out of date) before a person


def _heads(prs: list[PRRef]) -> dict[tuple[str, int], str]:
    return {(pr.repo, pr.number): pr.head_sha for pr in prs}


@fact_workflow("standard")
class Standard(Workflow):
    sandbox = "python"  # .fact/sandboxes/python/: Python 3.15, uv, Node and Claude Code

    approve_plan = Stage("Approve plan", StepKind.GATE)
    implement = Agent("Implement")
    checks = Checks("Lint and test", ["lint", "test"], fix=implement, max_fixes=MAX_FIX_ATTEMPTS)
    review = Agent("Review", answer=Review, pr_text=False)
    address = Agent("Address review", prompt="address_review", then=checks, pr_text=False)
    learn = Agent("Learn", required=False)  # one that does not pass leaves the earlier PR text in place
    ship = change_set_stages(rework=implement)

    async def steps(self) -> RunResult | None:
        if self.input.require_plan_approval and (stopped := await self._approve_plan()) is not None:
            return stopped
        implemented, review = await self._implemented()
        await self.learn()
        await self.mark_task_done()
        prs = await self.open_change_set(*self.pr_text(implemented), criteria=review.criteria)
        return await self._ci_green(prs, review)

    async def _implemented(self, context: str = "") -> tuple[str, Review]:
        """Implement (with `context`), loop the checks, review and address it; return the summary and the review."""
        implemented = await self.implement(context)
        await self.checks()
        review = (await self.review()).answer
        if review is not None and review.needs_changes:  # one round in v0; `address` loops the checks again
            await self.address(review_context(review))
        return implemented.summary, review or Review()

    async def _approve_plan(self) -> RunResult | None:
        """Ask a person to approve the task as planned: None if approved, else the run's end, `stopped`."""
        task = self.input.task
        details = {
            "summary": f"Approve the plan for {task.key}: {task.title}",
            "title": task.title,
            "path": task.path,
            "acceptance_criteria": task.acceptance_criteria,
        }
        answer = await self.gate(self.approve_plan, details)
        if answer.decision == GateDecision.APPROVE:
            return None
        text = f"plan rejected: {answer.note}" if answer.note else "plan rejected"
        return RunResult(outcome=RunOutcome.STOPPED, summary=text)

    async def _synced(self) -> RunResult | None:
        """Merge the base branch; once an agent resolved conflicts, loop the checks again. None when all is well."""
        synced = await self.sync_with_base()
        if synced == "resolved":
            await self.checks()
            return None
        if synced != "needs_human":
            return None
        return self._stuck("conflicts with the base branch still unresolved after the resolve sessions")

    async def _ci_green(self, prs: list[PRRef], review: Review) -> RunResult | None:
        """Wait for CI with fix sessions, asking a person each time it stays red; classify, then merge or wait."""
        if (stuck := await self._ci_loop(prs)) is not None:
            return stuck
        classification = await self.classify(self.prs, review)
        return await self._until_closed(self.prs, review, classification)

    async def _ci_loop(self, prs: list[PRRef]) -> RunResult | None:
        """Loop CI with fix sessions (a conflicting PR takes the base); None once green, else the run's end."""
        syncs = 0
        while True:
            ci = await self.until_ci_green(prs, fix_prompt="fix_ci", max_attempts=MAX_CI_FIX_ATTEMPTS)
            prs = self.prs
            if ci == "passed":
                return None
            if ci == "conflict" and syncs < MAX_BASE_SYNCS:
                syncs += 1
                if (stuck := await self._take_base()) is not None:
                    return stuck
                prs = self.prs
                continue
            urls = ", ".join(pr.url for pr in prs)
            if ci == "conflict":
                return self._stuck(f"still conflicting with the base branch after {syncs} merges: {urls}")
            return self._stuck(f"CI not green after up to {MAX_CI_FIX_ATTEMPTS} fix sessions: {urls}")

    async def _take_base(self) -> RunResult | None:
        """Merge the base branch (conflicts resolved, then the checks looped) and push it; None once pushed."""
        if (stuck := await self._synced()) is not None:
            return stuck
        await self.push_change_set()
        return None

    async def _until_closed(self, prs: list[PRRef], review: Review, classification: Classification) -> RunResult | None:
        """
        CI is green: merge a change set routed `auto_merge`, else relabel it, tell a person and wait for the PRs.

        A merge GitHub refuses as out of date takes the base (`_take_base`) and CI again, at most `MAX_BASE_SYNCS`
        times, and classifies again if that moved a PR's head; any other refusal goes to a person.
        """
        syncs = 0
        if classification.route == "auto_merge" and not self.input.auto_merge:
            classification = await self.route_to_review(prs, classification, AUTO_MERGE_OFF)
        while classification.route == "auto_merge":
            merged = await self.merge_change_set(prs, self.input.merge_method)
            if merged == "merged":
                return None  # the change set is merged: the run succeeded
            if merged != "out_of_date" or syncs == MAX_BASE_SYNCS:
                reason = MERGE_REFUSED if merged == "refused" else f"still out of date after {syncs} base merges"
                classification = await self.route_to_review(prs, classification, reason)
                break
            syncs += 1
            if (stuck := await self._take_base()) is not None:
                return stuck
            if (stuck := await self._ci_loop(self.prs)) is not None:
                return stuck
            if _heads(self.prs) != _heads(prs):  # the merge, a resolution or a CI fix changed what would merge
                classification = await self.classify(self.prs, review)
            prs = self.prs
        await self.notify_prs_ready(prs, reasons=classification.reasons)
        return await self.until_reviewed(prs, self._on_review)

    async def _on_review(self, event: ReviewEvent) -> RunResult | None:
        """Merge an approved PR alone once CI is green on its head; a review requesting changes gets a round."""
        if event.kind != "approved":
            return await self._review_round(event)
        pushed = _heads(self.prs)
        if (stuck := await self._ci_loop([event.pr])) is not None or _heads(self.prs) != pushed:
            return stuck  # or a CI fix moved the head: the approval was for another commit
        merged = await self.merge_change_set([event.pr], self.input.merge_method)
        if merged == "out_of_date":  # take the base and CI; the new head needs a new approval
            return await self._take_base() or await self._ci_loop(self.prs)
        if merged == "refused":
            await self.notify_merge_refused(event)
        return None  # merged: the next wait sees it

    async def _review_round(self, event: ReviewEvent) -> RunResult | None:
        """Reply to a review requesting changes, rework the change if the session says so, and ask for a review."""
        reply = await self.review_reply(event)
        if reply.answer is None:
            return step_ended(REVIEW_REPLY_STAGE, reply.step)
        if reply.decision == "implement":
            _, review = await self._implemented(rework_context(event, reply))
            await self.learn()
            await self.push_change_set(criteria=review.criteria)
            if (stuck := await self._ci_loop(self.prs)) is not None:
                return stuck
        await self.request_review(event.pr, [event.reviewer])
        return None

    def _stuck(self, summary: str) -> RunResult:
        """End the run `needs_human` on a loop out of attempts; the run-end hold says why on the task."""
        return RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary=summary)
