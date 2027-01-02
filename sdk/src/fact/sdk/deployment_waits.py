"""
An approval held for a deployment approval, a part of the review wait (`fact.sdk.review_wait`).

An approved PR whose CI job still waits for a person to approve the deployment keeps its approval until the job
finished: fact comments on the PR, sends one `deployment_approval` notification linking the Actions run, and the wait's
step says which environment to approve instead of asking for a review (`wait_details`). While it is held, another
approval of the same head is no event.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import POST_COMMENT
    from fact.core.ci_outputs import ApprovalWait
    from fact.core.deployment_approvals import approval_key, head_key
    from fact.core.enums import NotificationType
    from fact.core.gate_details import GateDetails, HeldDeployment
    from fact.core.notification_titles import deployment_approval_title
    from fact.core.review_inputs import PostCommentInput, ReviewEvent
    from fact.core.types import PRRef
    from fact.sdk.review_requests import ReviewRequests

if TYPE_CHECKING:
    from fact.sdk.run import Run

type Waits = Sequence[ApprovalWait]  # a CI wait's `awaiting_approval`


def wait_details(prs: Sequence[PRRef], held: Mapping[str, Waits]) -> GateDetails:
    """
    Return the `details` of a review wait's step over `prs`; `held` maps the URL of each PR with a held approval to its jobs.

    A held PR is not asked a review: the summary names its environments and links where to approve each. The jobs are
    data too (`awaiting_approval`), which the API and the UI read.
    """
    urls = [pr.url for pr in prs]
    waiting = [HeldDeployment(**job.model_dump(), pr=url) for url in urls for job in held.get(url, ())]
    sentences = []
    for url in (u for u in urls if u in held):
        jobs = "; ".join(f"{job.environment} ({job.check}) on {job.url}" for job in held[url])
        sentences.append(f"Approved, waiting for a deployment approval: {url}. Approve {jobs}.")
    if asked := [u for u in urls if u not in held]:
        sentences.append(f"Review, approve, merge or close: {', '.join(asked)}")
    details = GateDetails(summary=" ".join(sentences), prs=urls, pr_heads=[head_key(pr) for pr in prs])
    if waiting:
        details.awaiting_approval = waiting
    return details


class DeploymentWaits(ReviewRequests):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        # approvals of PRs whose CI still waits for a deployment approval: they merge once it settles green
        self._held_approvals: dict[tuple[str, int], ReviewEvent] = {}
        self._settled_waits: Counter[tuple[str, int]] = Counter()  # each PR's `approval_settled` events

    async def hold_approval(self, event: ReviewEvent, pr: PRRef, waits: Waits) -> None:
        """Keep the approval `event` while `pr`'s CI waits for `waits`, and say so on the PR and to a person."""
        self._held_approvals[pr.repo, pr.number] = event
        lines = "\n".join(f"- `{w.environment}` ({w.check}): **Review deployments** on {w.url}" for w in waits)
        body = (
            f"Approved by {event.reviewer}. fact merges this once CI is green on the head commit, the jobs below included: "
            f"each waits for a person to approve the deployment.\n\n{lines}"
        )
        await self.post_comment(event.pr, body, f"approval_pending:{event.review_id}")
        environments = ", ".join(dict.fromkeys(w.environment for w in waits))
        await self.run.human.notify(
            NotificationType.DEPLOYMENT_APPROVAL,
            deployment_approval_title(self.run.human.task_name, pr),
            f"Approve the deployment to {environments} so fact can merge the approved PR.\n\n"
            + "\n".join(f"- {w.environment} ({w.check}): Review deployments on {w.url}" for w in waits),
            waits[0].url,
            key=approval_key(pr, (w.check for w in waits), self._settled_waits[pr.repo, pr.number]),
        )

    def note_settled(self, events: Sequence[ReviewEvent]) -> None:
        """Count the waiting jobs that finished: what waits next is a new wait, with its own notification."""
        self._settled_waits.update(
            (e.pr.repo, e.pr.number) for e in events if e.review_event_type == "approval_settled"
        )

    def release_approval(self, pr: PRRef) -> ReviewEvent | None:
        """Stop holding the PR's approval and return it, if one was held."""
        return self._held_approvals.pop((pr.repo, pr.number), None)

    def held(self, prs: Sequence[PRRef]) -> dict[str, Waits]:
        """Return the waiting jobs of each PR of `prs` whose approval is held, by URL; none once no job of it waits."""
        return {
            pr.url: waits
            for pr in prs
            if (pr.repo, pr.number) in self._held_approvals and (waits := self.run.pull_requests.approvals([pr]))
        }

    async def post_comment(self, pr: PRRef, body: str, key: str) -> None:
        """Comment on the PR once per `key`, best effort: a failure is logged and the run goes on."""
        spec = PostCommentInput(run_id=self.run.input.run_id, repo=pr.repo, number=pr.number, body=body, key=key)
        try:
            await self.run.activity(POST_COMMENT, spec, bool)
        except ActivityError as exc:
            workflow.logger.warning("post_comment failed for %s: %s", pr.url, exc.cause or exc)
