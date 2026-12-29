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
- **Described again once CI is green** (`redescribe`): before classify, and each time CI is green again after a fix, a
  resolved conflict or a rework changed the code, the step's `redescribe` session answers the PRs' text and criteria
  from the final diff. An unmet criterion is a reason for review, and like a `review_before_merge` signal it holds the
  change set under `merge_all` too. Without a usable answer the text stays and a person's review is asked for.
- **A deployment approval is a person's**: CI settles without a job waiting for a person to approve its deployment
  (a GitHub environment's required reviewers; `outputs.awaiting_approval` of the CI wait), and the change set goes to
  `human_review` under any `on_green` (`hold_for_approval`), its reasons, its `prs_ready` and its PRs' `## Review`
  saying which environment waits and where to approve it. An approval of the PR merges it only once CI is green with
  no job waiting (else the PR waits again, `hold_approval`: no second approval is asked or taken); the review wait reads
  CI again once a waiting job finished (`approval_settled`): red takes a CI fix, a rejected deployment included.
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

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.classification import Classification
    from fact.core.enums import RunEndCause
    from fact.core.review_inputs import ReviewEvent
    from fact.core.run_output_keys import CHANGE_SET_KEY
    from fact.core.types import PRRef, RunOutput
    from fact.sdk.base_sync import SYNC_STAGE
    from fact.sdk.change_set_ci import ChangeSetCI, heads
    from fact.sdk.classification import approval_reasons
    from fact.sdk.converse import Conversation
    from fact.sdk.outcomes import RunEnded, needs_human, stage_end, step_ended
    from fact.sdk.redescribe import describe_again, keep, unmet_reasons
    from fact.sdk.review_contexts import rework_context
    from fact.sdk.review_wait import REVIEW_REPLY_STAGE

MAX_BASE_SYNCS = 2  # merges of the base per loop (a conflicting PR, a merge refused as out of date) before a person
MAX_APPROVED_SYNCS = 5  # merges of the base after an approval, as `main` moves on, before the run ends `needs_human`
AUTO_MERGE_OFF = "auto-merge is off for this workflow"
MERGE_REFUSED = "GitHub refused the merge (such as branch protection requiring an approval, or CI not green)"


def reviewed_before_merge(classification: Classification) -> bool:
    """Whether the change set touches a `review_before_merge_paths` glob: it waits for a person even under `merge_all`."""
    return any(signal.name == "review_before_merge" for signal in classification.signals)


class ChangeSetFlow(ChangeSetCI):
    """One call of a `ChangeSet` step on a run."""

    async def ship(self) -> RunOutput:
        """Open the change set, loop CI, then merge or wait for review; return the change set output."""
        run = self.run
        prs = await self.push()
        await run.tasks.report("prs_opened", prs=prs)
        await self.ci_loop(prs)
        await self.redescribe()
        if self.step.on_green != "wait":
            await self.merge_or_review(await self.classify())
        else:
            reasons = approval_reasons(run.pull_requests.approvals(run.prs))
            self.held = [*self.held, *reasons]  # told again only while a job still waits (`ask_review`)
            await self.until_closed(list(run.prs), reasons=[*self.concerns, *reasons])
        return run.outputs[CHANGE_SET_KEY]

    async def redescribe(self) -> None:
        """
        Describe a change that moved since the last time again, from its final diff, and update its open PRs.

        The reasons it gave for a review before (`concerns`) are replaced wherever they were told: a later ask, and the
        PRs' `## Review`, which a rework never classifies again.
        """
        step, run = self.step, self.run
        if step.redescribe is None or not self.undescribed:
            return
        self.undescribed = False
        before = self.concerns
        answer, described = await describe_again(run, step.redescribe, self.harness)
        if isinstance(answer, str):
            workflow.logger.warning("%s", answer)
            self.concerns, self.unmet = [answer], False
        else:
            self.review = keep(run, answer, self.review)
            self.concerns = unmet_reasons(answer.criteria)
            self.unmet = bool(self.concerns)
        self.reasons = [*self.concerns, *(r for r in self.reasons if r not in before)]
        if run.change_set is not None and (rated := run.change_set.classification) is not None:
            reasons = [*self.concerns, *(r for r in rated.reasons if r not in before)]
            rated = rated.model_copy(update={"reasons": reasons})
            run.change_set = run.change_set.model_copy(update={"classification": rated})
        await run.pull_requests.update(await step.describe_slot(step, run), step.redescribe.id, described)

    async def classify(self) -> Classification:
        """Classify the PRs at their heads, by the step's rules and beside its classifier."""
        step, run = self.step, self.run
        return await run.classifier.classify(
            run.prs,
            self.review,
            rules=step.classify_on(run),
            harness=self.harness,
            classifier=step.classifier,
            concerns=self.concerns,
        )

    async def merge_or_review(self, classification: Classification) -> None:
        """
        CI is green: merge a change set routed `auto_merge`, else relabel it, tell a person and wait for the PRs.

        Under `merge_all` a change set routed `human_review` merges too, unless it touches a review-before-merge path or
        has an unmet criterion.

        A merge GitHub refuses as out of date takes the base and CI again, at most `max_base_syncs` times, and
        classifies again if that moved a PR's head; any other refusal goes to a person.
        """
        run, syncs, prs = self.run, 0, list(self.run.prs)
        after, classification = await self.route_on_green(prs, classification, None)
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
                await self.redescribe()
                classification = await self.classify()
            prs = list(run.prs)
            after, classification = await self.route_on_green(prs, classification, after)
        await self.until_closed(prs, reasons=classification.reasons)

    async def route_on_green(
        self, prs: Sequence[PRRef], classification: Classification, after: list[str] | None
    ) -> tuple[list[str] | None, Classification]:
        """
        Hold for a deployment approval, then under `merge_all` route a `human_review` change set `auto_merge`.

        Returns the reasons to tell once the PRs merged (`after`, those given before kept) and the classification.
        A change set touching a review-before-merge path, with an unmet criterion, or waiting on a deployment approval
        stays `human_review`.
        """
        waiting = bool(self.run.pull_requests.approvals(prs))  # a deployment approval is a person's, `merge_all` or not
        classification = await self.hold_for_approval(prs, classification)
        held = waiting or self.unmet or reviewed_before_merge(classification)
        merge_all = self.step.on_green == "merge_all" and not held
        if classification.route != "human_review" or not merge_all:
            return after, classification
        reasons = [*(after or []), *(r for r in classification.reasons if r not in (after or []))]
        return reasons, classification.model_copy(update={"route": "auto_merge"})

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
            await self.redescribe()
            current = next(pr for pr in self.run.prs if (pr.repo, pr.number) == key)
            if waits := self.run.pull_requests.approvals([current]):  # the approved job's result is not known yet
                await self.run.reviews.hold_approval(event, current, waits)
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
        if (approved := self.run.reviews.release_approval(event.pr)) is not None:
            await self.merge_approved(approved)
        else:
            await self.ci_loop([pr for pr in self.run.prs if (pr.repo, pr.number) == key])
            await self.redescribe()

    async def comment_round(self, event: ReviewEvent) -> None:
        """Answer a Comment review with replies only: nothing changes, no review is asked again, the PR waits again."""
        await self.reply_to(event)

    async def reply_to(self, event: ReviewEvent) -> Conversation:
        """Run the review's `review_reply` session and post its replies; end the run if it gave no usable answer."""
        reply = await self.run.reviews.review_reply(event, harness=self.harness)
        if reply.answer is None:
            raise RunEnded(step_ended(self.run, REVIEW_REPLY_STAGE, reply.step))
        return reply

    async def review_round(self, event: ReviewEvent) -> None:
        """
        Reply to a review requesting changes, rework the change if the session says so, and ask for a review.

        An approval of the PR held for a deployment (`approval_settled`) is dropped: GitHub replaced it with this review.
        """
        run = self.run
        self.run.reviews.release_approval(event.pr)
        reply = await self.reply_to(event)
        if reply.decision == "implement":
            self.review = await run.workflow.rework(rework_context(event, reply)) or self.review
            if self.review is not None:
                run.criteria = list(self.review.criteria)
            before = heads(run.prs)
            self.undescribed = heads(await self.push()) != before or self.undescribed
            await self.ci_loop(list(run.prs))
            await self.redescribe()
        await run.reviews.request_review(event.pr, [event.reviewer])
        await self.ask_review(run.prs)
