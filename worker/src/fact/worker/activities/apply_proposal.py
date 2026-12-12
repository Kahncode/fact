"""
`apply_proposal`: write a planning proposal once a person committed it, or a run nobody watches files it (`report`).

The control worker holds the tracker's write access, the planning agent never does: the activity writes the proposal
through the project's task source (`fact.core.tasks.proposals.apply`: parents first, sub-issues, blocked-by links,
statuses, then the edits, then the session's own task when the proposal supersedes it; labels fact does not define
are dropped and logged), then asks the API to hydrate every task it wrote, so the mirror has them when it returns. A
proposal that would leave the session's tracker task (`task_key`) an idea is refused before anything is written.
It is idempotent, so Temporal retries it freely: a task an earlier attempt created is found by its marker.

With `notify` (a run nobody watches, `report`), it then sends one `task_filed` notification per task created
(`POST /api/v1/notifications`, best effort: a failure logs), about that task, keyed `<run id>:task_filed:<task key>`, so
a retried Apply, which finds its tasks again, sends no second one. A secret the GitHub client scrubbed from a title or a
body it wrote sends one `secret_scrubbed`, keyed `<run id>:secret_scrubbed:apply_proposal` (`notify_scrubbed`). An edit sends none, and so does an Apply a person
made (a planning session's Commit plan, an interactive Apply). The framework's `follow_ups` step
(`fact.worker.activities.follow_ups`) always sends the same, through `_notify_filed`: no person files a follow-up.
"""

from urllib.parse import quote

import httpx
from fact.core.activity_contract import APPLY_PROPOSAL
from fact.core.activity_inputs import NotifyInput
from fact.core.enums import NotificationType
from fact.core.github import GitHubError
from fact.core.logging import bind_run, get_logger
from fact.core.proposal import ApplyProposalInput, ApplyResult, ProposedTask
from fact.core.settings import get_settings
from fact.core.tasks.proposals import TaskWriter, apply
from fact.worker.activities.task_status import API_PREFIX, TaskStatusActivities, permanent
from fact.worker.scrubbed_posts import notify_scrubbed
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

BODY_LINES = 3  # a `task_filed`'s body: the first lines of the task's own
TEXT_MAX_CHARS = 300  # `NotifyInput`'s title and key limit


def filed_notification(run_id: str, project: str, task: ProposedTask, key: str) -> NotifyInput:
    """Return the `task_filed` notification of the task `key` run `run_id` created from `task` in `project`."""
    lines = [line.strip() for line in task.body.splitlines()]
    lead = [line for line in lines if line and not line.startswith("#")][:BODY_LINES]
    return NotifyInput(
        run_id=run_id,
        notification_type=NotificationType.TASK_FILED,
        title=task.title[:TEXT_MAX_CHARS],
        body="\n".join(lead),
        link=f"/projects/{quote(project, safe='')}/tasks/{quote(key, safe='')}",
        dedupe_key=f"{run_id}:task_filed:{key}"[:TEXT_MAX_CHARS],
        task_key=key,
    )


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
            api_url = (self._settings or get_settings()).api_url
            try:
                async with notify_scrubbed(self._http, api_url, spec.run_id, "apply_proposal"):
                    result = await apply(writer, spec.proposal, spec.run_id, spec.task_key)
            except GitHubError as exc:
                if permanent(exc):
                    raise ApplicationError(str(exc), non_retryable=True) from exc
                raise
            except ValueError as exc:  # a key naming no issue, or a proposal leaving its session's task an idea
                raise ApplicationError(str(exc), non_retryable=True) from exc
            superseded = [result.superseded] if result.superseded else []
            for key in dict.fromkeys([*result.created.values(), *result.edited, *superseded]):
                await self._hydrate(key)
            if result.dropped_labels:
                log.warning("proposal_labels_dropped", dropped_labels=result.dropped_labels)
            log.info("proposal_applied", created=len(result.created), edited=len(result.edited))
            if spec.notify:
                await self._notify_filed(spec.run_id, spec.project, spec.proposal.create, result.created)
            return result

    async def _notify_filed(
        self, run_id: str, project: str, tasks: list[ProposedTask], created: dict[str, str]
    ) -> None:
        """Send one `task_filed` per task `created` (its key by ref) from `tasks`; best effort, as `notify` is."""
        by_ref = {task.ref: task for task in tasks}
        for ref, key in created.items():
            await self._send_filed(filed_notification(run_id, project, by_ref[ref], key))

    async def _send_filed(self, notification: NotifyInput) -> None:
        """Send one `task_filed`; a failure logs: the tasks are written whatever happens to it."""
        if self._http is None:
            return
        url = f"{(self._settings or get_settings()).api_url.rstrip('/')}{API_PREFIX}/notifications"
        try:
            response = await self._http.post(url, json=notification.model_dump(mode="json"))
        except httpx.HTTPError as exc:
            log.warning("task_filed_notify_failed", dedupe_key=notification.dedupe_key, error=str(exc))
            return
        if response.is_error:
            log.warning(
                "task_filed_notify_failed",
                dedupe_key=notification.dedupe_key,
                status=response.status_code,
                error=response.text[:300],
            )
