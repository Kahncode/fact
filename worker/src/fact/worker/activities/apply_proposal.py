"""
`apply_proposal`: write the tasks a planning run proposes once a person applied them (`08-planning.md`, Proposal and Apply).

The control worker holds the tracker's write access, the planning agent never does: the activity writes the proposal
through the project's task source (`fact.core.tasks.proposals.apply`: parents first, sub-issues, blocked-by links,
statuses, then the edits; labels fact does not define are dropped and logged), then asks the API to hydrate every
task it wrote, so the mirror has them when it returns.
It is idempotent, so Temporal retries it freely: a task an earlier attempt created is found by its marker.
"""

from fact.core.activity_contract import APPLY_PROPOSAL, ApplyProposalInput, ApplyResult
from fact.core.github import GitHubError
from fact.core.logging import bind_run, get_logger
from fact.core.tasks.proposals import TaskWriter, apply
from fact.worker.activities.task_status import TaskStatusActivities, permanent
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)


class ApplyProposalActivities(TaskStatusActivities):
    """Shares `report_status`'s way to the project's task source and its write-through hydrate."""

    async def _writer(self, project: str) -> TaskWriter:
        source = await self._project_source(project)
        if source is None:
            msg = f"project {project} has no task source fact can write"
            raise ApplicationError(msg, non_retryable=True)
        if not isinstance(source, TaskWriter):
            msg = f"project {project}'s task source cannot create tasks: only GitHub Issues can for now"
            raise ApplicationError(msg, non_retryable=True)
        return source

    @activity.defn(name=APPLY_PROPOSAL)
    async def apply_proposal(self, spec: ApplyProposalInput) -> ApplyResult:
        with bind_run(spec.run_id):
            writer = await self._writer(spec.project)
            try:
                result = await apply(writer, spec.proposal, spec.run_id)
            except GitHubError as exc:
                if permanent(exc):
                    raise ApplicationError(str(exc), non_retryable=True) from exc
                raise
            except ValueError as exc:  # a key naming no issue
                raise ApplicationError(str(exc), non_retryable=True) from exc
            for key in dict.fromkeys([*result.created.values(), *result.edited]):
                await self._hydrate(key)
            if result.dropped_labels:
                log.warning("proposal_labels_dropped", dropped_labels=result.dropped_labels)
            log.info("proposal_applied", created=len(result.created), edited=len(result.edited))
            return result
