"""
Requesting a PR's review on GitHub, a part of the run's review wait (`fact.sdk.review_wait`).

The first `prs_ready` for a PR requests its review (`request_first_reviews`, once per run and PR): from the task's
assignees as they are then, else the project's `reviewers`, else the repository's owner when that is a user account
(`docs/spec/reviews.md`, Who is asked for a review). After a review requested changes, `request_review` asks its author
again. Both are best effort.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import REQUEST_REVIEW
    from fact.core.review_inputs import RequestReviewInput
    from fact.core.types import PRRef
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run


class ReviewRequests(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._requested: set[tuple[str, int]] = set()  # the PRs (repo, number) whose review was requested first

    async def request_first_reviews(self, prs: Sequence[PRRef]) -> None:
        """Request a review on each of `prs` not asked for one yet in this run and not merged by fact."""
        for pr in prs:
            key = (pr.repo, pr.number)
            if key in self._requested or key in self.run.fact_merged:
                continue
            self._requested.add(key)
            await self._send(pr, self.run.input.reviewers, self.run.input.task.key)

    async def request_review(self, pr: PRRef, reviewers: Sequence[str]) -> None:
        """Ask `reviewers` to review the PR again, best effort: a failure is logged and the run goes on."""
        await self._send(pr, reviewers, None)

    async def _send(self, pr: PRRef, reviewers: Sequence[str], task_key: str | None) -> None:
        logins = [r for r in reviewers if r]
        spec = RequestReviewInput(run_id=self.run.input.run_id, pr=pr, reviewers=logins, task_key=task_key)
        try:
            await self.run.activity(REQUEST_REVIEW, spec, type(None))
        except ActivityError as exc:
            workflow.logger.warning("request_review failed for %s: %s", pr.url, exc.cause or exc)
