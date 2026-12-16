"""
Waiting for review, a component of the run, GitHub's review flow (`docs/spec/standard-workflow.md`).

`until_reviewed` follows every PR of the change set until each is merged or closed, handing each approval, each
review requesting changes and each Comment review to the workflow; a PR fact merges is seen merged by the next wait.
`wait_for_review` waits until something happens on the open PRs and returns it, at most one event per PR: `merged`,
`closed`, `taken_over` (the PR's head is a commit the run did not push: the run ends `needs_human` before any review
event is acted on, `fact.sdk.heads`), `approved` (an `APPROVED` review on any commit: it holds through fact's own pushes), `changes_requested` (a
`CHANGES_REQUESTED` review, which a later approval replaces) or `commented` (a `COMMENTED` review with a body or inline
comments, answered by a reply-only round; an approval overtakes those submitted before it) or `approval_settled` (a CI
job that waited for a person to approve its deployment, `PullRequestSteps.awaited`, has finished: the workflow reads CI
again). `merged`, `approved`, `commented` and `approval_settled` end the wait's step passed, anything else `needs_human`; the step's `details.review_event_types` lists
the events that ended it, which tells the API whether the review answered the run's `prs_ready` (a Comment round does
not, `fact.api.notification_resolve`).
Every review it returns (and every `COMMENTED` review an approval overtakes) is added to `handled_reviews`, workflow state that survives worker restarts, so the same
review never starts a second round or a second merge attempt; reviews submitted before the run started are ignored,
so a new run on a PR an earlier run opened does not answer that run's reviews again. All of a run's waits share `REVIEW_TIMEOUT` (30 days); each attempt of the activity is one round of polls, and Temporal's retry timer
waits between rounds (`POLL_RETRY`), so no activity is held for the wait. With webhooks on, a `github_event` signal on
one of the PRs cancels that timer and polls at once (`fact.sdk.wakes`); the timer stays 60 s either way.
`review_reply` runs one round's conversation (`converse` with the `review_reply` prompt) over the review and every
comment since fact last pushed or last replied, deciding `implement` or `reply` for a review requesting changes and only
`reply` for a Comment review; `request_review` asks the reviewer to look again;
`note_pushed_after_approval` says on a PR fact merged what it pushed after the approval; `ask_review_after_merge`
mentions the repository owner on a PR `merge_all` merged although classify asked for a review;
`note_approval_pending` says on an approved PR that it merges once its deployment approval has run green.

`ReviewWaitSteps` uses the run's `input`, `next_attempt`, `prs`, `pushed_at`, `conversations.converse`, `activity`,
`pull_requests.record_change_set`, and `human` (its notes, notifications and gate recording helpers).
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        POST_COMMENT,
        RECORD_GATE_ANSWERED,
        RECORD_GATE_OPENED,
        REQUEST_REVIEW,
        WAIT_FOR_REVIEW,
    )
    from fact.core.activity_specs import REVIEW_TIMEOUT
    from fact.core.enums import ChangeSetState, NotificationType, StepOutcome
    from fact.core.gates import NOTE_MAX_CHARS, GateAnswer, GateDecision, OpenGate, wake_target
    from fact.core.payload_text import cut_text
    from fact.core.review_inputs import PostCommentInput, RequestReviewInput, ReviewEvent, WaitForReviewInput
    from fact.core.types import PRRef, RunResult
    from fact.sdk.component import Component
    from fact.sdk.converse import Conversation, comments_text
    from fact.sdk.failures import CONTEXT_MAX_BYTES
    from fact.sdk.human import gate_id

if TYPE_CHECKING:
    from fact.sdk.run import Run

REVIEW_STAGE = "wait_for_review"
REVIEW_REPLY_STAGE = "review_reply"
REVIEW_DECISIONS = ("implement", "reply")
COMMENT_DECISIONS = ("reply",)  # a Comment review's round only answers: it never changes the code
MIN_WAIT = timedelta(minutes=1)  # once the 30 days are spent, the next wait times out after this and fails the run
PASSING_EVENTS = frozenset({"merged", "approved", "commented", "approval_settled"})


class ReviewWaitSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self.handled_reviews: list[int] = []  # review ids `wait_for_review` returned: never acted on twice
        self._review_deadline: datetime | None = None  # when the run's 30 days of review end, from its first wait
        self._replied_at: datetime | None = None  # when the last review round read its comments

    async def until_reviewed(
        self, prs: Sequence[PRRef], on_review: Callable[[ReviewEvent], Awaitable[RunResult | None]]
    ) -> RunResult | None:
        """
        Wait for review until every PR of `prs` is merged or closed; then record the change set and return None.

        The change set is recorded `merged` if all were merged, else `closed`; a PR merged by someone other than fact
        (not in `Run.fact_merged`) makes it a human review (`Run.human_review`). `on_review` acts on an `approved`,
        `changes_requested` or `commented` event: None to wait again, or the run's end, which
        this returns. The PRs are waited for at their latest pushed head (`prs`); with no PR there is nothing to wait
        for.
        """
        keys = {(pr.repo, pr.number) for pr in prs}
        ended: dict[tuple[str, int], str] = {}
        waiting = list(prs)
        while waiting:
            for event in await self.wait_for_review(waiting):
                if event.review_event_type in {"merged", "closed"}:
                    ended[event.pr.repo, event.pr.number] = event.review_event_type
                    if (
                        event.review_event_type == "merged"
                        and (event.pr.repo, event.pr.number) not in self.run.fact_merged
                    ):
                        self.run.human_review = True  # a person merged it themselves
                elif (end := await on_review(event)) is not None:
                    return end
            waiting = [pr for pr in self.run.prs if (pr.repo, pr.number) in keys - ended.keys()]
        if ended:
            merged = all(state == "merged" for state in ended.values())
            await self.run.pull_requests.record_change_set(ChangeSetState.MERGED if merged else ChangeSetState.CLOSED)
        return None

    async def wait_for_review(self, prs: Sequence[PRRef], stage_id: str = REVIEW_STAGE) -> list[ReviewEvent]:
        """
        Wait until something happens on one of `prs` (each still open) and return what, in `prs` order.

        The wait is a gate-like step (stage `stage_id`, executor `gate`), one per call: the run shows as waiting, and all
        of the step's time is human wait time. Nobody answers it through `answer_gate`; GitHub does. If the wait fails
        (the run's 30 days pass, or GitHub refuses), its step is ended `needs_human` and the error raised.
        """
        attempt = self.run.next_attempt(stage_id)
        urls = [pr.url for pr in prs]
        details = {"summary": f"Review, approve, merge or close: {', '.join(urls)}", "prs": urls}
        gate = OpenGate(
            gate_id=gate_id(stage_id, attempt),
            stage=stage_id,
            stage_id=stage_id,
            attempt=attempt,
            details=details,
            opened_at=workflow.now(),
        )  # never in `_open_gates`, so `answer_gate` cannot answer it
        human = self.run.human
        step_id = await human.record_gate(RECORD_GATE_OPENED, human.opened_input(gate), str)
        if self._review_deadline is None:
            self._review_deadline = workflow.now() + REVIEW_TIMEOUT
        spec = WaitForReviewInput(
            run_id=self.run.input.run_id,
            prs=list(prs),
            handled_reviews=list(self.handled_reviews),
            reviews_since=workflow.info().start_time,  # a reused PR's older reviews were earlier runs' to answer
            own_heads=self.run.heads.owned(),
            awaiting_approval=self.run.pull_requests.awaited(prs),
        )
        await self.run.long_waits.enter()  # a long wait: a review asking for changes asks for a slot and a workspace
        try:
            events = await self.run.wakes.race(
                [wake_target(pr.repo, pr.number) for pr in prs], lambda: self._poll(spec)
            )
        except ActivityError as exc:
            await self._end_review(gate, step_id, GateDecision.REJECT, f"waiting failed: {exc.cause or exc}")
            raise
        self.handled_reviews += [e.review_id for e in events if e.review_id is not None]
        self.handled_reviews += [older for e in events for older in [*e.older_approvals, *e.overtaken_comments]]
        passed = all(e.review_event_type in PASSING_EVENTS for e in events)
        note = ", ".join(f"{e.pr.url}: {e.review_event_type}" for e in events)
        events_seen = [e.review_event_type for e in events]
        decision = GateDecision.APPROVE if passed else GateDecision.REJECT
        await self._end_review(gate, step_id, decision, note, events_seen)
        for event in events:  # a PR pushed to by someone else ends the run before any review is acted on
            if event.review_event_type == "taken_over":
                self.run.heads.check_pr(event.pr, event.head)
        return events

    async def _poll(self, spec: WaitForReviewInput) -> list[ReviewEvent]:
        """
        Poll until something happened, within what is left of the run's 30 days: the `wait_for_review` activity.

        Its retry timer polls every 60 s (`POLL_RETRY`); a webhook delivery may wake the wait sooner
        (`fact.sdk.wakes`), which cancels this and polls again at once.
        """
        assert self._review_deadline is not None  # noqa: S101 - set by `wait_for_review` before it polls
        left = max(self._review_deadline - workflow.now(), MIN_WAIT)
        return await self.run.activity(WAIT_FOR_REVIEW, spec, list[ReviewEvent], max_duration=left)

    async def review_reply(
        self, event: ReviewEvent, stage_id: str = REVIEW_REPLY_STAGE, prompt: str = "review_reply"
    ) -> Conversation:
        """
        Answer a review with one read-only session; its replies are posted.

        The session reads the review and every comment since fact last pushed (or last replied). For a review
        requesting changes its decision is `implement` (with `instructions` for the implement session) or `reply`; for
        a Comment review (`commented`) it is only `reply`: its replies change nothing.
        """
        since = max((t for t in (self.run.pushed_at, self._replied_at) if t is not None), default=None)
        self._replied_at = workflow.now()
        pr = event.pr
        commented = event.review_event_type == "commented"
        if commented:
            context = (
                f"## The review\n\nReview {event.review_id} by @{event.reviewer} is a Comment review on {pr.url} "
                f"(head `{pr.head_sha}`): it neither approves nor requests changes. Answer it: your replies change "
                "nothing, and your only decision is `reply`. Its comments, and every comment on the PR since fact last "
                "pushed or replied, are below."
            )
        else:
            context = (
                f"## The review\n\nReview {event.review_id} by @{event.reviewer} requested changes on {pr.url} "
                f"(head `{pr.head_sha}`). Its comments, and every comment on the PR since fact last pushed, are below."
            )
        return await self.run.conversations.converse(
            stage_id,
            prompt,
            repo=pr.repo,
            number=pr.number,
            decisions=COMMENT_DECISIONS if commented else REVIEW_DECISIONS,
            since=since,
            review_id=event.review_id,
            context=context,
        )

    async def request_review(self, pr: PRRef, reviewers: Sequence[str]) -> None:
        """Ask `reviewers` to review the PR again, best effort: a failure is logged and the run goes on."""
        spec = RequestReviewInput(run_id=self.run.input.run_id, pr=pr, reviewers=[r for r in reviewers if r])
        try:
            await self.run.activity(REQUEST_REVIEW, spec, type(None))
        except ActivityError as exc:
            workflow.logger.warning("request_review failed for %s: %s", pr.url, exc.cause or exc)

    async def note_pushed_after_approval(self, event: ReviewEvent, merged: PRRef) -> None:
        """
        Comment on `merged` what fact pushed after the approval `event` (a base merge, resolutions, CI fixes).

        Nothing when the PR merged at the approved commit. Best effort: a failure is logged and the run goes on.
        """
        if not event.commit_id or event.commit_id == merged.head_sha:
            return
        compare = f"{merged.url.split('/pull/')[0]}/compare/{event.commit_id}...{merged.head_sha}"
        body = (
            f"Merged at `{merged.head_sha[:12]}`, approved by {event.reviewer} at `{event.commit_id[:12]}`. fact pushed "
            f"after that approval without asking for a new one (a merge of the base branch, conflicts it resolved, CI "
            f"fixes): [what changed since the approval]({compare})."
        )
        await self.post_comment(merged, body, f"pushed_after_approval:{event.review_id}")

    async def ask_review_after_merge(self, prs: Sequence[PRRef], reasons: Sequence[str]) -> None:
        """Mention each merged PR's repository owner with why classify asked for a review, to review it now."""
        lines = "\n".join(f"- {reason}" for reason in reasons) or "- (no reason given)"
        for pr in prs:
            owner = pr.repo.split("/")[0]
            body = (
                f"@{owner} fact merged this without a review, but classify asked for one. Please review it after the "
                f"fact:\n\n{lines}"
            )
            await self.post_comment(pr, body, "review_after_merge")

    async def note_approval_pending(self, event: ReviewEvent, waits: Sequence[Mapping[str, str]]) -> None:
        """Say on an approved PR that it merges once the deployment approvals its CI waits for have run green."""
        lines = "\n".join(f"- `{w['environment']}` ({w['check']}): **Review deployments** on {w['url']}" for w in waits)
        body = (
            f"Approved by {event.reviewer}. fact merges this once CI is green on its head, the jobs below included: "
            f"each waits for a person to approve its deployment.\n\n{lines}"
        )
        await self.post_comment(event.pr, body, f"approval_pending:{event.review_id}")

    async def post_comment(self, pr: PRRef, body: str, key: str) -> None:
        """Comment on the PR once per `key`, best effort: a failure is logged and the run goes on."""
        spec = PostCommentInput(run_id=self.run.input.run_id, repo=pr.repo, number=pr.number, body=body, key=key)
        try:
            await self.run.activity(POST_COMMENT, spec, bool)
        except ActivityError as exc:
            workflow.logger.warning("post_comment failed for %s: %s", pr.url, exc.cause or exc)

    async def notify_merge_refused(self, event: ReviewEvent) -> None:
        """Tell a person an approved PR did not merge (branch protection, say): the run waits for them, once per review."""
        pr = event.pr
        title = f"{self.run.input.task.key}: {pr.url} is approved, but GitHub refused the merge"
        body = f"@{event.reviewer} approved it; `{pr.head_sha}` did not merge. Merge or close it; the run waits for it."
        workflow.logger.warning("%s is approved, but GitHub refused the merge: waiting for a person", pr.url)
        await self.run.human.notify(
            NotificationType.PRS_READY, title, body, pr.url, key=f"merge_refused:{event.review_id}"
        )

    async def _end_review(
        self,
        gate: OpenGate,
        step_id: str | None,
        decision: GateDecision,
        note: str,
        review_event_types: Sequence[str] = (),
    ) -> None:
        """End the wait's step; its `details` record the events that ended it (`review_event_types`, in PR order)."""
        gate = gate.model_copy(update={"details": {**gate.details, "review_event_types": list(review_event_types)}})
        outcome = StepOutcome.PASSED if decision == GateDecision.APPROVE else StepOutcome.NEEDS_HUMAN
        answer = GateAnswer(gate_id=gate.gate_id, decision=decision, note=cut_text(note, NOTE_MAX_CHARS))
        human = self.run.human
        human.note_outcome(gate.stage_id, gate.attempt, outcome)
        answered = human.answered_input(gate, answer, step_id, outcome)
        await human.record_gate(RECORD_GATE_ANSWERED, answered, type(None))


def rework_context(event: ReviewEvent, conversation: Conversation) -> str:
    """Build the `$context` of the implement session a review round's `implement` decision starts."""
    instructions = conversation.answer.instructions if conversation.answer else ""
    intro = (
        f"## Review round\n\n@{event.reviewer} requested changes on {event.pr.url}. The change is already on the "
        "branch and in the open PR: change it as asked, on top of what is there, and commit."
    )
    parts = [
        intro,
        f"### What to change\n\n{instructions or 'See the review comments below.'}",
        f"### Review comments\n\n{comments_text(conversation.comments)}",
    ]
    return cut_text("\n\n".join(parts), CONTEXT_MAX_BYTES)
