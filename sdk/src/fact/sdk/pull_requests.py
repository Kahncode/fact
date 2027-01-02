"""
The mechanics that act on the run's PRs: push and open them, wait for CI, merge.

The `ChangeSet` step (`fact.sdk.change_set_step`) runs them through its slots. `PullRequestSteps` is a component of the
run: it uses the run's `input`, `workspace`, `next_attempt`, `human.note_outcome`, `activity`, `record`,
`lifecycle.record_output`, `follow_up_steps.remember`, and the `pr_title`, `pr_summary`, `pr_fallback`, `assumptions`, `spec_ambiguous`, `prs`,
`pushed_heads`, `pushed_at` and `change_set` it holds. A push fact refused because its commits hold a secret the runner
holds (`PUSH_SECRET_REFUSED`) ends the run `needs_human`. Every push records the change set as the run's output (`record_output`),
`open`; a merge of all its PRs records it `merged`, saying how it merged (`MergeReview`: `human_review` once the
run acted on a maintainer's approval or a person merged a PR, `Run.human_review`; else `auto_merged`). Waiting for review is in `fact.sdk.review_wait`.
Each wait for CI keeps the jobs its PR's head waits on for a deployment approval (`awaiting_approval`, from the step's
outputs), which hold the change set for a person (`fact.sdk.change_set_flow`) and which the review wait watches.
"""

import itertools
from collections.abc import Sequence
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from temporalio import workflow
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        MERGE_CHANGE_SET,
        OPEN_CHANGE_SET,
        PUSH_BRANCH,
        PUSH_SECRET_REFUSED,
        RECORD_STEP_OUTCOME,
        UPDATE_CHANGE_SET,
        WAIT_FOR_CI,
    )
    from fact.core.change_set_inputs import (
        CIPoll,
        MergeAnswer,
        MergeChangeSetInput,
        MergeResult,
        PRDescription,
        UpdateChangeSetInput,
        UpdateChangeSetResult,
        WaitForCIInput,
    )
    from fact.core.ci_outputs import ApprovalWait, CIOutputs
    from fact.core.enums import ChangeSetState, MergeReview, StepOutcome
    from fact.core.gates import wake_target
    from fact.core.payload_text import limit_text
    from fact.core.review_inputs import AwaitedApproval
    from fact.core.run_output_keys import change_set_output
    from fact.core.step_inputs import StepOutcomeInput
    from fact.core.types import SUMMARY_MAX_BYTES, MergeMethod, PRRef, RepoCheckout, StepResult
    from fact.sdk.change_set import (
        assumptions_output,
        change_set_input,
        default_title,
        push_input,
        spec_ambiguous_output,
        text_output,
    )
    from fact.sdk.component import Component
    from fact.sdk.outcomes import folded_end, needs_human

if TYPE_CHECKING:
    from fact.sdk.run import Run

PUSH_STAGE = "push"
OPEN_PR_STAGE = "open_pr"
CI_STAGE = "wait_for_ci"
FIX_CI_STAGE = "fix_ci"
MERGE_STAGE = "merge"
CI_TIMEOUT = timedelta(minutes=60)  # give up on checks still running after this long
CI_POLL = timedelta(seconds=30)  # between two polls of the wait for CI: a workflow timer a webhook cuts short


class PullRequestSteps(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        # by PR, as the last wait for CI on it read them: its head, and its jobs waiting for a deployment approval
        self._approvals: dict[tuple[str, int], tuple[PRRef, list[ApprovalWait]]] = {}
        self.merge_reason = ""  # why the last `merge_change_set` did not merge; `ChangeSet` clears it before its slot

    def approvals(self, prs: Sequence[PRRef]) -> list[ApprovalWait]:
        """Return the CI jobs of `prs` waiting for a deployment approval at the last CI read."""
        return [w for pr in prs for w in self._approvals.get((pr.repo, pr.number), (pr, []))[1]]

    def awaited(self, prs: Sequence[PRRef]) -> list[AwaitedApproval]:
        """Return the same for the review wait to watch: each PR at the head CI was read on, with its waiting checks."""
        found = [self._approvals.get((pr.repo, pr.number)) for pr in prs]
        return [
            AwaitedApproval(pr=read, checks=sorted({w.check for w in waits}))
            for read, waits in filter(None, found)
            if waits
        ]

    def pr_text(self) -> tuple[str, str]:
        """
        PR title and summary: what an agent wrote to its outputs, else a conventional title from the task.

        Without a `summary` answer, the summary of the first session that writes the PR text (implement's).
        """
        run = self.run
        task = run.input.task
        return run.pr_title or default_title(task), run.pr_summary or run.pr_fallback or task.title

    def remember(self, result: StepResult, *, pr_text: bool) -> None:
        """
        Keep what a passed session wrote for the PR description.

        Its `assumptions` (fix sessions may add some too), its `follow_ups` (`fact.sdk.follow_ups`) and its
        `spec_ambiguous` verdict always; with `pr_text`, a non-empty `title` replaces the earlier one, and with it its
        non-empty `summary` (every session answers a summary, its step's: one that answers no title, as an `address`
        that did not change what the PR does, keeps the earlier PR text), and the first one's step summary is the
        fallback.
        """
        run = self.run
        run.follow_up_steps.remember(result)
        run.assumptions += [a for a in assumptions_output(result) if a not in run.assumptions]
        run.spec_ambiguous = run.spec_ambiguous or spec_ambiguous_output(result)
        if pr_text:
            if title := text_output(result, "title"):
                run.pr_title = title
                run.pr_summary = text_output(result, "summary") or run.pr_summary
            run.pr_fallback = run.pr_fallback or result.summary.strip() or None

    async def push(
        self, description: PRDescription, repo: RepoCheckout | None = None, *, closes: bool = True
    ) -> list[PRRef]:
        """
        Push the branch and open or update its PR with `description`, as the next attempts of `push` and `open_pr`.

        `push_branch` pushes from the workspace; `open_change_set` then reads the branch from GitHub and opens the PR,
        or updates it with the new title and body (`## Review`, once classified, is kept). Sets `prs`, `pushed_heads`,
        `pushed_at` and `change_set`, and records the change set as the run's output, `open`. `repo`: where, else the
        run's first repository; `closes`: whether merging it does the task (a chat's `.fact/` change does not).
        """
        run = self.run
        previous = run.change_set
        run.change_set = change_set_input(
            run.input,
            await run.workspace(),
            description,
            classification=previous.classification if previous is not None else None,
            attempt=run.next_attempt(OPEN_PR_STAGE),
            repo=repo,
            closes=closes,
        )
        pushed = push_input(run.input, run.change_set, run.next_attempt(PUSH_STAGE))
        try:
            head = await run.activity(PUSH_BRANCH, pushed, str)  # what fact pushed, not GitHub's read
        except ActivityError as exc:
            if isinstance(exc.cause, ApplicationError) and exc.cause.type == PUSH_SECRET_REFUSED:
                run.human.note_outcome(PUSH_STAGE, pushed.attempt, StepOutcome.NEEDS_HUMAN)
                msg = f"the push was refused: {exc.cause.message}"
                raise needs_human(msg, end=folded_end(run, PUSH_STAGE)) from exc
            raise
        run.pushed_heads.add(head)
        run.pushed[pushed.repo] = head
        run.human.note_outcome(PUSH_STAGE, pushed.attempt, StepOutcome.PASSED)
        run.prs = await run.activity(OPEN_CHANGE_SET, run.change_set, list[PRRef])
        run.pushed_at = workflow.now()
        run.human.note_outcome(OPEN_PR_STAGE, run.change_set.attempt, StepOutcome.PASSED)
        await self.record_change_set(ChangeSetState.OPEN)
        return run.prs

    async def update(self, description: PRDescription, stage_id: str, described: StepResult | None) -> None:
        """
        Give the open PRs a new title and body with no push; their heads stay.

        It is part of the step that described the change, `described` (None: its activity failed, so nothing more is
        recorded) of stage `stage_id`: that step's outputs name the PRs updated (`prs`), and an update that fails makes
        it `failed_error`, saying why, before the failure ends the run.
        """
        run = self.run
        if run.change_set is None:
            msg = "no change set: call `push` first"
            raise RuntimeError(msg)
        run.change_set = run.change_set.model_copy(update={"title": description.title, "body": description.body})
        step_id = described.step_id if described is not None else None
        spec = UpdateChangeSetInput(
            run_id=run.input.run_id, change_set=run.change_set, prs=list(run.prs), step_id=step_id
        )
        try:
            updated = await run.activity(UPDATE_CHANGE_SET, spec, UpdateChangeSetResult)
        except ActivityError as exc:
            if not run.stop_requested():  # a stop is no failure of the update
                run.human.note_outcome(stage_id, run.attempts(stage_id), StepOutcome.FAILED_ERROR)
                error = limit_text(f"the PRs' text could not be updated: {exc.cause or exc}", SUMMARY_MAX_BYTES)
                await self._record_update(described, {"error": error}, StepOutcome.FAILED_ERROR)
                run.lifecycle.failed_end = folded_end(run, stage_id)
            raise
        found = {"prs": [pr.model_dump() for pr in run.prs]}
        if updated.warning is not None:
            earlier = described.outputs.get("warning") if described is not None else None
            found["warning"] = f"{earlier}\n{updated.warning}" if earlier else updated.warning
        await self._record_update(described, found)

    async def _record_update(
        self, described: StepResult | None, outputs: dict[str, Any], outcome: StepOutcome | None = None
    ) -> None:
        """Add `outputs` to those of the step that described the change, and give it `outcome` when there is one."""
        if described is None or described.step_id is None:
            return
        spec = StepOutcomeInput(
            run_id=self.run.input.run_id,
            step_id=described.step_id,
            outcome=outcome,
            outputs={**described.outputs, **outputs},
        )
        await self.run.record(RECORD_STEP_OUTCOME, spec)

    async def record_change_set(self, state: ChangeSetState) -> None:
        """
        Record the change set as the run's output: its PRs at their latest pushed head, and `state`.

        A merged one says how it merged: `human_review` when the run acted on a maintainer's approval or a person
        merged a PR (`Run.human_review`), else `auto_merged` (fact merged it with no one's review).
        """
        run = self.run
        review = None
        if state == ChangeSetState.MERGED:
            review = MergeReview.HUMAN_REVIEW if run.human_review else MergeReview.AUTO_MERGED
        await run.lifecycle.record_output(change_set_output(list(run.prs), state, merge_review=review))

    async def wait_for_ci(self, pr: PRRef, stage_id: str = CI_STAGE, rerun_jobs: Sequence[int] = ()) -> StepResult:
        """
        Wait for CI on the PR's head commit: `passed` or `failed_checks` (`outputs.timed_out` if it never ended).

        One step, polled every `CI_POLL` by a short `wait_for_ci` activity with a workflow timer in between, so no
        activity is held for the wait; each poll says whether it ends the wait (`fact.worker.activities.ci`). Each poll
        also reads the PR's head: a commit the run did not push ends the run `needs_human` (`fact.sdk.heads`), the
        poll's step ended `needs_human` too. A `github_event` on the PR (webhooks on: a push to it, a check suite done)
        cuts the timer short (`fact.sdk.wakes`). `rerun_jobs`, the Actions jobs re-run just before (`fact.sdk.ci_reruns`),
        count as pending until their new attempt is listed, so the wait never ends on their previous failure.
        """
        run = self.run
        attempt = run.next_attempt(stage_id)
        started = workflow.now()
        done = False
        for poll in itertools.count(1):
            spec = WaitForCIInput(
                run_id=run.input.run_id,
                stage_id=stage_id,
                attempt=attempt,
                pr=pr,
                started_at=started,
                poll=poll,
                waited_s=(workflow.now() - started).total_seconds(),
                done_before=done,
                timeout_s=CI_TIMEOUT.total_seconds(),
                own_heads=run.heads.owned(),
                rerun_jobs=list(rerun_jobs),
            )
            targets = [wake_target(pr.repo, pr.number)]
            mark = run.wakes.mark(targets)  # before the poll, so a wake during it cuts the sleep short
            polled = await run.activity(WAIT_FOR_CI, spec, CIPoll)
            if polled.result is not None:
                run.human.note_outcome(stage_id, attempt, polled.result.outcome)
            if polled.head is not None:  # pushed to by someone else: the run ends, CI green or red
                run.heads.check(polled.head)
            if polled.result is not None:
                self._approvals[pr.repo, pr.number] = (pr, CIOutputs.of(polled.result).awaiting_approval)
                return polled.result
            done = polled.done
            await run.wakes.sleep(targets, CI_POLL, since=mark)
        raise AssertionError  # unreachable: `itertools.count` never ends

    async def merge_change_set(self, prs: Sequence[PRRef], method: MergeMethod = "squash") -> MergeResult:
        """
        Merge the PRs (each at its pushed head SHA) without a person: `merged`, or why GitHub refused one.

        `out_of_date`: the PR conflicts with or is behind its base, which `sync_with_base` fixes; `refused`: anything
        else (branch protection, the head moved on), so wait for a person. What it merged is in
        `Run.fact_merged`, why it did not merge in `merge_reason`. Each call is the next attempt of the stage
        `merge`, whose step did not pass unless every PR merged; its outcome decides nothing here, the result does.
        """
        self.merge_reason = ""
        if not prs:
            return "refused"
        run = self.run
        attempt = run.next_attempt(MERGE_STAGE)
        spec = MergeChangeSetInput(
            run_id=run.input.run_id, prs=list(prs), method=method, stage_id=MERGE_STAGE, attempt=attempt
        )
        answer = await run.activity(MERGE_CHANGE_SET, spec, MergeAnswer)
        merged, self.merge_reason = answer.result, answer.reason
        run.human.note_outcome(
            MERGE_STAGE, attempt, StepOutcome.PASSED if merged == "merged" else StepOutcome.FAILED_ERROR
        )
        if merged == "merged":
            run.fact_merged |= {(pr.repo, pr.number) for pr in prs}
        if merged == "merged" and {(pr.repo, pr.number) for pr in run.prs} <= {(pr.repo, pr.number) for pr in prs}:
            await self.record_change_set(ChangeSetState.MERGED)
        return merged
