"""
The steps that act on the run's PRs: open and push, comment the cost, wait for CI and fix it, merge.

`PullRequestSteps` is a component of the run: it uses the run's `input`, `workspace`, `check_results`, `next_attempt`,
`human.note_outcome`, `agents.session`, `tasks.report`, `activity`, `record`, `lifecycle.record_output`, and the
`pr_title`, `pr_summary`, `assumptions`, `spec_ambiguous`, `prs`, `pushed_at` and `change_set` it holds. Every push records the
change set as the run's output (`record_output`), `open`; a merge of all its PRs records it `merged`. Waiting for review is in
`fact.sdk.review_wait`.
"""

from collections.abc import Sequence
from datetime import timedelta
from typing import Literal

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import (
        MERGE_CHANGE_SET,
        OPEN_CHANGE_SET,
        POST_COST_COMMENT,
        PUSH_BRANCH,
        WAIT_FOR_CI,
        CriterionResult,
        MergeChangeSetInput,
        MergeMethod,
        MergeResult,
        PostCostCommentInput,
        WaitForCIInput,
    )
    from fact.core.enums import ChangeSetState, StepOutcome
    from fact.core.types import PRRef, StepResult, change_set_output
    from fact.sdk.change_set import (
        assumptions_output,
        change_set_input,
        default_title,
        push_input,
        spec_ambiguous_output,
        text_output,
    )
    from fact.sdk.component import Component
    from fact.sdk.failures import ci_failure_context

PUSH_STAGE = "push"
OPEN_PR_STAGE = "open_pr"
CI_STAGE = "wait_for_ci"
FIX_CI_STAGE = "fix_ci"
CI_TIMEOUT = timedelta(minutes=60)  # give up on checks still running after this long; `wait_for_ci`'s spec adds 5 min
# how `until_ci_green` ended: green, a PR conflicting with its base (merge the base), or out of fixes
CIOutcome = Literal["passed", "conflict", "needs_human"]


class PullRequestSteps(Component):
    def pr_text(self, fallback_summary: str = "") -> tuple[str, str]:
        """PR title and summary: what an agent wrote to its outputs, else a conventional title from the task."""
        run = self.run
        task = run.input.task
        return run.pr_title or default_title(task), run.pr_summary or fallback_summary or task.title

    def remember(self, result: StepResult, *, pr_text: bool) -> None:
        """
        Keep what a passed session wrote for the PR description.

        Its `assumptions` (fix sessions may add some too) and its `spec_ambiguous` verdict always; with `pr_text`, its
        `title` and `summary` replace the earlier ones.
        """
        run = self.run
        run.assumptions += [a for a in assumptions_output(result) if a not in run.assumptions]
        run.spec_ambiguous = run.spec_ambiguous or spec_ambiguous_output(result)
        if pr_text:
            run.pr_title = text_output(result, "title") or run.pr_title
            run.pr_summary = text_output(result, "summary") or run.pr_summary

    async def open_change_set(self, title: str, summary: str, criteria: Sequence[CriterionResult] = ()) -> list[PRRef]:
        """Push, open the PR, and post its link on the task; `criteria`, from a review, replace the task's list."""
        run = self.run
        run.change_set = change_set_input(
            run.input,
            await run.workspace(),
            title,
            summary,
            run.check_results,
            criteria=list(criteria),
            assumptions=run.assumptions,
            spec_ambiguous=run.spec_ambiguous,
        )
        prs = await self.push_change_set()
        await run.tasks.report("prs_opened", prs=prs)
        return prs

    async def push_change_set(self, criteria: Sequence[CriterionResult] | None = None) -> list[PRRef]:
        """
        Push the branch again and update its PR, as the next attempts of `push` and `open_pr`; sets `prs`, `pushed_at`.

        `push_branch` pushes from the workspace; `open_change_set` then reads the branch from GitHub. The description takes the new assumptions, and `criteria` (from a new review) when given.
        """
        run = self.run
        if run.change_set is None:
            msg = "no change set: call `open_change_set` first"
            raise RuntimeError(msg)
        if criteria is not None:
            run.change_set = run.change_set.model_copy(update={"criteria": list(criteria)})
        update = {
            "attempt": run.next_attempt(OPEN_PR_STAGE),
            "check_results": list(run.check_results),  # a review round runs the checks again
            "assumptions": list(run.assumptions),  # a CI fix session may have added some
            "spec_ambiguous": run.spec_ambiguous,
        }
        spec = run.change_set.model_copy(update=update)
        pushed = push_input(run.input, spec, run.next_attempt(PUSH_STAGE))
        await run.activity(PUSH_BRANCH, pushed, str)
        run.human.note_outcome(PUSH_STAGE, pushed.attempt, StepOutcome.PASSED)
        run.prs = await run.activity(OPEN_CHANGE_SET, spec, list[PRRef])
        run.pushed_at = workflow.now()
        run.human.note_outcome(OPEN_PR_STAGE, spec.attempt, StepOutcome.PASSED)
        await self.record_change_set(ChangeSetState.OPEN)
        return run.prs

    async def record_change_set(self, state: ChangeSetState) -> None:
        """Record the change set as the run's output: its PRs at their latest pushed head, and `state`."""
        await self.run.lifecycle.record_output(change_set_output(list(self.run.prs), state))

    async def post_cost_comment(self, prs: Sequence[PRRef]) -> None:
        """Comment the run's time and cost per step and per model on each PR, or update it; best effort."""
        if prs:
            await self.run.record(POST_COST_COMMENT, PostCostCommentInput(run_id=self.run.input.run_id, prs=list(prs)))

    async def wait_for_ci(self, pr: PRRef, stage_id: str = CI_STAGE) -> StepResult:
        """Wait for CI on the PR's head commit: `passed` or `failed_checks` (`outputs.timed_out` if it never ended)."""
        spec = WaitForCIInput(
            run_id=self.run.input.run_id,
            stage_id=stage_id,
            attempt=self.run.next_attempt(stage_id),
            pr=pr,
            timeout_s=CI_TIMEOUT.total_seconds(),
        )
        result = await self.run.activity(WAIT_FOR_CI, spec, StepResult)
        self.run.human.note_outcome(stage_id, spec.attempt, result.outcome)
        return result

    async def until_ci_green(
        self,
        prs: Sequence[PRRef],
        fix_prompt: str,
        max_attempts: int,
        *,
        stage_id: str = CI_STAGE,
        fix_stage: str = FIX_CI_STAGE,
    ) -> CIOutcome:
        """
        Wait for CI on every PR; on failure, a fresh `fix_stage` session gets the failing jobs, then push and wait again.

        `max_attempts` caps the fix sessions. Returns `passed`; `conflict` at once when a PR conflicts with its base
        (GitHub runs no CI on it: the workflow merges the base, `sync_with_base`, pushes and calls this again); or
        `needs_human` once the fixes are exhausted, a fix session does not pass or commits nothing, or CI never
        finished. `prs` holds the PRs at their latest head SHA.
        """
        current = list(prs)
        for fixes in range(max_attempts + 1):
            results = [(pr, await self.wait_for_ci(pr, stage_id)) for pr in current]
            failed = [(pr, r) for pr, r in results if r.outcome != StepOutcome.PASSED]
            if not failed:
                return "passed"
            if any(r.outputs.get("conflict") for _, r in failed):
                return "conflict"
            if fixes == max_attempts or any(r.outputs.get("timed_out") for _, r in failed):
                break  # a fix cannot make a stuck CI finish
            pushed = await self._fix_ci(failed, fix_prompt, fix_stage)
            if pushed is None:
                break
            if [pr.head_sha for pr in pushed] == [pr.head_sha for pr in current]:
                workflow.logger.warning("%s: the fix session committed nothing; CI would fail the same way", fix_stage)
                break
            current = pushed
        return "needs_human"

    async def _fix_ci(
        self, failed: list[tuple[PRRef, StepResult]], fix_prompt: str, fix_stage: str
    ) -> list[PRRef] | None:
        """Run a CI fix session and push what it committed; None if it did not pass."""
        fixed = await self.run.agents.session(fix_stage, fix_prompt, context=ci_failure_context(failed), pr_text=False)
        if fixed.outcome != StepOutcome.PASSED:
            return None
        return await self.push_change_set()

    async def merge_change_set(self, prs: Sequence[PRRef], method: MergeMethod = "squash") -> MergeResult:
        """
        Merge the PRs (each at its pushed head SHA) without a person: `merged`, or why GitHub refused one.

        `out_of_date`: the PR conflicts with or is behind its base, which `sync_with_base` fixes; `refused`: anything
        else (branch protection, the head moved on), so wait for a person. Once merged, `merged_by_fact` is set and
        the run's end notifies no one.
        """
        if not prs:
            return "refused"
        run = self.run
        spec = MergeChangeSetInput(run_id=run.input.run_id, prs=list(prs), method=method)
        merged: MergeResult = await run.activity(MERGE_CHANGE_SET, spec, str)  # type: ignore[assignment]
        run.merged_by_fact = run.merged_by_fact or merged == "merged"
        if merged == "merged" and {(pr.repo, pr.number) for pr in run.prs} <= {(pr.repo, pr.number) for pr in prs}:
            await self.record_change_set(ChangeSetState.MERGED)
        return merged
