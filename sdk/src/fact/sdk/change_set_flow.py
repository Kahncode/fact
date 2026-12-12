"""
The path `ChangeSet` (`fact.sdk.change_set_step`) runs, with the framework's opinions built in.

Open the PRs (`describe`, then `open`), loop CI with `ci_fix` sessions, then merge or wait for review:

- **Base sync only when GitHub says so**: a PR GitHub reports conflicting while CI is awaited, or a merge refused as
  out of date, takes the base (`sync_with_base`: a merge commit, conflicts resolved by a session, then every `Checks`
  step of the workflow again), a push and CI again, at most `max_base_syncs` times per loop.
- **The head-SHA guard**: a PR merges only at the head CI passed on; a push on the way needs CI again.
- **An approval holds through fact's pushes**: an approved PR is merged, synced with its base and fixed for CI without
  asking for a new approval, up to `max_approved_syncs` base merges, then the run ends `needs_human`; fact comments
  what it pushed after the approval. A head that is not one of the run's own commits (someone else took the branch
  over) ends the run `needs_human` (`fact.sdk.heads`): at the CI poll or the review round that reads it, and before
  fact acts on an approval or a review.
- **Merge all, review after**: with `on_green="merge_all"`, a change set classify routed `human_review` is merged as an
  auto-merge (the same path, a refusal included), and the merged PR gets a comment mentioning the repository owner with
  the reasons, so they review it after the fact. A change set touching one of the rules' `review_before_merge_paths`
  (its `review_before_merge` signal) is the exception: it waits for review as under `merge`.
- **A deployment approval is a person's**: CI settles without a job waiting for a person to approve its deployment
  (a GitHub environment's required reviewers; `outputs.awaiting_approval` of the CI wait), and the change set goes to
  `human_review` under any `on_green` (`hold_for_approval`), its reasons, its `prs_ready` and its PRs' `## Review`
  saying which environment waits and where to approve it. An approval of the PR merges it only once CI is green with
  no job waiting (else the PR waits again, `note_approval_pending`); the review wait reads CI again once a waiting job
  finished (`approval_settled`): red takes a CI fix, a rejected deployment included.
- **Merge or wait**: with `on_green="merge"`, a change set classified `auto_merge` by a step whose `auto_merge` is on
  is merged (`merge` slot); otherwise its PRs are relabelled `fact:needs-review` with why, `prs_ready` is sent, and
  each PR follows GitHub's review flow (`until_reviewed`): an approval merges it once CI is green, a review
  requesting changes gets a `review_reply` session, whose `implement` runs the workflow's `rework` and loops CI again,
  then review is asked again. A Comment review gets a reply-only round (`comment_round`): the same session, whose
  only decision is `reply`, its replies posted, then the PR waits again: no rework, no review asked again, no
  `prs_ready`.
- **One ask per review round**: each round waiting on a person's review sends its own `prs_ready` (the first keyed
  `prs_ready`, each review asked again after a round `prs_ready:<n>`, with the same reasons); the API resolves it once
  that round's `wait_for_review` step ends (`fact.api.notification_resolve`), as a review answered it.

A loop out of attempts ends the run `needs_human` with the PRs open, with no gate, and says which stage ended it and how
(`RunResult.end`: `wait_for_ci`, `sync_base` or `resolve_conflicts`).
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import ReviewEvent
    from fact.core.classification import Classification
    from fact.core.enums import RunEndCause, StepOutcome
    from fact.core.types import CHANGE_SET_KEY, PRRef, RunOutput, StepResult
    from fact.sdk.base_sync import SYNC_STAGE, unresolved
    from fact.sdk.checks import Checks
    from fact.sdk.ci_logs import write_ci_logs
    from fact.sdk.classification import approval_reasons
    from fact.sdk.converse import Conversation
    from fact.sdk.failures import ci_failure_context
    from fact.sdk.outcomes import RunEnded, needs_human, stage_end, step_ended
    from fact.sdk.pull_requests import CI_STAGE
    from fact.sdk.review import Review
    from fact.sdk.review_wait import REVIEW_REPLY_STAGE, rework_context
    from fact.sdk.stages import declarations

if TYPE_CHECKING:
    from fact.sdk.change_set_step import ChangeSet
    from fact.sdk.run import Run

# how a CI loop ended: green, a PR conflicting with its base (merge the base), or for a person: out of fixes, CI never
# finished, or a fix that did not pass (`RunEndCause`)
CIOutcome = Literal["passed", "conflict", "out_of_attempts", "timed_out", "not_passed"]
MAX_BASE_SYNCS = 2  # merges of the base per loop (a conflicting PR, a merge refused as out of date) before a person
MAX_APPROVED_SYNCS = 5  # merges of the base after an approval, as `main` moves on, before the run ends `needs_human`
AUTO_MERGE_OFF = "auto-merge is off for this workflow"
MERGE_REFUSED = "GitHub refused the merge (such as branch protection requiring an approval, or CI not green)"


def heads(prs: list[PRRef]) -> dict[tuple[str, int], str]:
    return {(pr.repo, pr.number): pr.head_sha for pr in prs}


def reviewed_before_merge(classification: Classification) -> bool:
    """Whether the change set touches a `review_before_merge_paths` glob: it waits for a person even under `merge_all`."""
    return any(signal.name == "review_before_merge" for signal in classification.signals)


class ChangeSetFlow:
    """One call of a `ChangeSet` step on a run."""

    def __init__(self, step: ChangeSet, run: Run, review: Review | None) -> None:
        self.step = step
        self.run = run
        self.review = review
        self.reasons: Sequence[str] = ()  # why a person reviews, from classify: told again on every ask
        self.asks = 0  # the review rounds asked of a person, each its own `prs_ready`
        self.held: Sequence[str] = ()  # the reasons `hold_for_approval` added: replaced by the current ones on an ask
        # approvals of PRs whose CI still waits for a deployment approval: they merge once it settles green
        self.approved: dict[tuple[str, int], ReviewEvent] = {}

    async def ship(self) -> RunOutput:
        """Open the change set, loop CI, then merge or wait for review; return the change set output."""
        run = self.run
        prs = await self.push()
        await run.tasks.report("prs_opened", prs=prs)
        await self.ci_loop(prs)
        if self.step.on_green != "wait":
            await self.merge_or_review(await run.classifier.classify(run.prs, self.review, rules=self.step.classify))
        else:
            reasons = approval_reasons(run.pull_requests.approvals(run.prs))
            self.held = [*self.held, *reasons]  # told again only while a job still waits (`ask_review`)
            await self.until_closed(list(run.prs), reasons=reasons)
        return run.outputs[CHANGE_SET_KEY]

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
                msg = f"CI not green after up to {fixes} fix sessions: {urls}"
                end = stage_end(self.run, CI_STAGE, RunEndCause(ci), fixes)
            raise needs_human(msg, end=end)

    async def until_ci_green(self, prs: list[PRRef]) -> CIOutcome:
        """
        Wait for CI on every PR; on failure, a `ci_fix` session gets the failing jobs, then push and wait again.

        Returns `passed`; `conflict` at once when a PR conflicts with its base (GitHub runs no CI on it); or why a
        person is needed: `out_of_attempts` once the fixes are exhausted, `timed_out` when CI never finished, or
        `not_passed` when a fix does not pass.

        CI is always read again after a fix: a fix that committed nothing reads it on the same head (a person may have
        re-run it), counted as a fix used. A fix during which the branch took the base (its question answered across
        a fresh workspace's catch-up, so the session was superseded rather than resumed on a stale failure) is not
        counted: the merge is pushed and CI read on the new head, and a fresh fix follows if it is red again.
        """
        current = list(prs)
        limit = self.step.max_ci_fixes_on(self.run)
        fixes = 0
        while True:
            results = [(pr, await self.run.pull_requests.wait_for_ci(pr)) for pr in current]
            failed = [(pr, r) for pr, r in results if r.outcome != StepOutcome.PASSED]
            if not failed:
                return "passed"
            if any(r.outputs.get("conflict") for _, r in failed):
                return "conflict"
            if any(r.outputs.get("timed_out") for _, r in failed):
                return "timed_out"  # a fix cannot make a stuck CI finish
            if fixes == limit:
                return "out_of_attempts"
            merges = self.run.base_sync.base_merges
            pushed = await self._fix_ci(failed)
            if pushed is None:
                return "not_passed"
            if self.run.base_sync.base_merges > merges:
                workflow.logger.info("the branch took the base during the CI fix; reading CI on the new head")
            else:
                fixes += 1
                if heads(pushed) == heads(current):
                    workflow.logger.info("the CI fix committed nothing; reading CI again on the same head")
            current = pushed

    async def _fix_ci(self, failed: list[tuple[PRRef, StepResult]]) -> list[PRRef] | None:
        """
        Run the `ci_fix` slot and push what it committed (a base merge included); None if it did not pass.

        The failed jobs' whole logs are written in the workspace first, and their paths named in the slot's context.
        """
        logs = await write_ci_logs(self.run, failed)  # the whole logs, for the session to search
        if not await self.step.ci_fix_slot(self.step, self.run, ci_failure_context(failed, logs)):
            return None
        return await self.push()

    async def take_base(self) -> None:
        """Merge the base branch (conflicts resolved, then the checks looped again) and push it."""
        synced = await self.run.base_sync.sync_with_base()
        if synced == "needs_human":
            raise unresolved(self.run, "conflicts with the base branch still unresolved after the resolve sessions")
        if synced == "resolved":  # an agent changed code: the workflow's checks again
            for checks in [d for d in declarations(type(self.run.workflow)) if isinstance(d, Checks)]:
                await checks.run_on(self.run)
        await self.push()

    async def merge_or_review(self, classification: Classification) -> None:
        """
        CI is green: merge a change set routed `auto_merge`, else relabel it, tell a person and wait for the PRs.

        Under `merge_all` a change set routed `human_review` merges too, unless it touches a review-before-merge path.

        A merge GitHub refuses as out of date takes the base and CI again, at most `max_base_syncs` times, and
        classifies again if that moved a PR's head; any other refusal goes to a person.
        """
        run, syncs, prs = self.run, 0, list(self.run.prs)
        after: list[str] | None = None  # `merge_all`: why classify asked for a review, told once the PRs merged
        waiting = bool(run.pull_requests.approvals(prs))  # a deployment approval is a person's, `merge_all` or not
        classification = await self.hold_for_approval(prs, classification)
        merge_all = self.step.on_green == "merge_all" and not reviewed_before_merge(classification) and not waiting
        if classification.route == "human_review" and merge_all:
            after, classification = classification.reasons, classification.model_copy(update={"route": "auto_merge"})
        if classification.route == "auto_merge" and not self.step.auto_merge:
            classification = await run.classifier.route_to_review(prs, classification, AUTO_MERGE_OFF)
        while classification.route == "auto_merge":
            merged = await self.step.merge_slot(self.step, run, prs)
            if merged == "merged":
                if after is not None:
                    await run.reviews.ask_review_after_merge(run.prs, after)
                return
            if merged != "out_of_date" or syncs == self.step.max_base_syncs:
                reason = MERGE_REFUSED if merged == "refused" else f"still out of date after {syncs} base merges"
                classification = await run.classifier.route_to_review(prs, classification, reason)
                break
            syncs += 1
            await self.take_base()
            await self.ci_loop(list(run.prs))
            if heads(run.prs) != heads(prs):  # the merge, a resolution or a CI fix changed what would merge
                classification = await run.classifier.classify(run.prs, self.review, rules=self.step.classify)
            prs = list(run.prs)
            classification = await self.hold_for_approval(prs, classification)
        await self.until_closed(prs, reasons=classification.reasons)

    async def hold_for_approval(self, prs: Sequence[PRRef], classification: Classification) -> Classification:
        """
        Route the change set to `human_review` while CI waits for a person to approve a deployment, saying where.

        Like a `review_before_merge` signal, it holds under `merge_all` too. Reasons already given are not added again.
        """
        reasons = [
            r for r in approval_reasons(self.run.pull_requests.approvals(prs)) if r not in classification.reasons
        ]
        if not reasons:
            return classification
        self.held = [*self.held, *reasons]
        return await self.run.classifier.route_to_review(prs, classification, *reasons)

    async def until_closed(self, prs: list[PRRef], reasons: Sequence[str]) -> None:
        """Tell a person the PRs are ready, and follow their review until every PR is merged or closed."""
        self.reasons = reasons
        await self.ask_review(prs)
        await self.run.reviews.until_reviewed(prs, self.on_review)

    async def ask_review(self, prs: Sequence[PRRef]) -> None:
        """Tell a person the PRs wait for their review: a `prs_ready` of its own for each round."""
        self.asks += 1
        key = "" if self.asks == 1 else f"prs_ready:{self.asks}"
        current = approval_reasons(self.run.pull_requests.approvals(prs))  # a push since may wait on a new run
        reasons = [r for r in self.reasons if r not in self.held and r not in current] + current
        await self.run.human.notify_prs_ready(prs, reasons=reasons, key=key)

    async def on_review(self, event: ReviewEvent) -> None:
        """Merge an approved PR alone (`merge_approved`); a review requesting changes or a Comment review gets a round."""
        self.run.heads.check_pr(event.pr, event.head)  # someone else's push: the run ends before acting on a review
        if event.review_event_type == "approved":
            await self.merge_approved(event)
        elif event.review_event_type == "approval_settled":
            await self.approval_settled(event)
        elif event.review_event_type == "commented":
            await self.comment_round(event)
        else:
            await self.review_round(event)

    async def merge_approved(self, event: ReviewEvent) -> None:
        """
        Merge an approved PR once CI is green on its head; the approval holds through every push fact makes on the way.

        The change set it completes is recorded `human_review` (`Run.human_review`). A merge refused as out of date, or
        a conflict CI sees, takes the base: at most `max_approved_syncs` base merges
        in all, then the run ends `needs_human`. Any other refusal tells a person and waits.
        """
        self.run.human_review = True  # a maintainer approved before fact merges: whatever merges now had a review
        key = (event.pr.repo, event.pr.number)
        left = self.step.max_approved_syncs  # every base merge after the approval counts, a conflict CI saw too
        while True:
            left -= await self.ci_loop([pr for pr in self.run.prs if (pr.repo, pr.number) == key], max_syncs=left)
            current = next(pr for pr in self.run.prs if (pr.repo, pr.number) == key)
            if waits := self.run.pull_requests.approvals([current]):  # the approved job's result is not known yet
                self.approved[key] = event
                await self.run.reviews.note_approval_pending(event, waits)
                return
            merged = await self.step.merge_slot(self.step, self.run, [current])
            if merged == "merged":
                await self.run.reviews.note_pushed_after_approval(event, current)
                return
            if merged == "refused":
                await self.run.reviews.notify_merge_refused(event)
                return
            if left == 0:
                limit = self.step.max_approved_syncs
                msg = f"{event.pr.url} is approved, but still out of date after {limit} base merges"
                raise needs_human(msg, end=stage_end(self.run, SYNC_STAGE, RunEndCause.OUT_OF_ATTEMPTS, limit))
            left -= 1
            await self.take_base()

    async def approval_settled(self, event: ReviewEvent) -> None:
        """
        Read CI again on the PR, as any check, once a CI job that waited for a deployment approval finished.

        Red takes the CI fix path (a rejected deployment is a failed check); an approval of the PR held for it merges
        once CI is green with no job left waiting (`merge_approved`); else the PR waits for its review again.
        """
        key = (event.pr.repo, event.pr.number)
        if (approved := self.approved.pop(key, None)) is not None:
            await self.merge_approved(approved)
        else:
            await self.ci_loop([pr for pr in self.run.prs if (pr.repo, pr.number) == key])

    async def comment_round(self, event: ReviewEvent) -> None:
        """Answer a Comment review with replies only: nothing changes, no review is asked again, the PR waits again."""
        await self.reply_to(event)

    async def reply_to(self, event: ReviewEvent) -> Conversation:
        """Run the review's `review_reply` session and post its replies; end the run if it gave no usable answer."""
        reply = await self.run.reviews.review_reply(event)
        if reply.answer is None:
            raise RunEnded(step_ended(REVIEW_REPLY_STAGE, reply.step))
        return reply

    async def review_round(self, event: ReviewEvent) -> None:
        """
        Reply to a review requesting changes, rework the change if the session says so, and ask for a review.

        An approval of the PR held for a deployment (`approval_settled`) is dropped: GitHub replaced it with this review.
        """
        run = self.run
        self.approved.pop((event.pr.repo, event.pr.number), None)
        reply = await self.reply_to(event)
        if reply.decision == "implement":
            self.review = await run.workflow.rework(rework_context(event, reply)) or self.review
            if self.review is not None:
                run.criteria = list(self.review.criteria)
            await self.push()
            await self.ci_loop(list(run.prs))
        await run.reviews.request_review(event.pr, [event.reviewer])
        await self.ask_review(run.prs)
