"""
`apply_proposal`: write a planning proposal once a person committed it, or a run nobody watches files it (`report`).

The control zone holds the tracker's write access, the planning agent never does: the activity writes the proposal
through the project's task source (`fact.core.proposal_apply.apply`: parents first, sub-issues, blocked-by links,
statuses, then the edits, then the tasks it closes, then the session's own task as the proposal's `subject` says; labels fact does not define
are dropped and logged), then asks the API to hydrate every task it wrote, so the mirror has them when it returns. A
proposal whose subject does not fit the session's tracker task (`task_key`), such as one leaving an idea an idea, is
refused before anything is written. For a subject that asks more than tracker writes (`goes_on`, `waits`, `replaced`),
it then has the API end it (`POST /api/v1/projects/{project}/tasks/{key}/plan-ending`, `fact.api.routers.plan_endings`):
the answer given, the hold released, a run waiting at a gate stopped, open PRs closed, a gate's chat's gate answered.
For each task the plan closes, the same route settles its open chat and resolves its notifications, as Drop does.
It is idempotent, so Temporal retries it freely: a task an earlier attempt created is found by its marker.

Before its first write it reads which of the tasks it would edit, close or supersede a run has started, from fact's own runs
(`GET /api/v1/projects/{project}/started-tasks`, `fact.core.started_tasks`), and refuses the whole proposal, writing
nothing, when `started_refusal` says so (`ApplicationError` of type `TaskStarted`): a planning commit checked it before
the spec landed, and a task may have started since. A run created at or after `writing_since`, when the commit began
writing tasks, never counts: an earlier attempt's own writes may have started it (the session's own task marked ready).
The error's detail is the attempt refused: past the first, an earlier attempt may have written some of the tasks.
A task to close must also be an issue of the tracker (`CheckedTasks.untracked`), which the task source says.
`read_started_tasks` is that read alone, for the commit's first check.

With `notify` (a run nobody watches, `report`), it then sends one `task_filed` notification per task created
(`POST /api/v1/notifications`, best effort: a failure logs), about that task, keyed `<run id>:task_filed:<task key>`, so
a retried Apply, which finds its tasks again, sends no second one. A secret the GitHub client scrubbed from a title or a
body it wrote sends one `secret_scrubbed`, keyed `<run id>:secret_scrubbed:apply_proposal` (`notify_scrubbed`). An edit sends none, and so does an Apply a person
made (a planning session's Commit plan, an interactive Apply). The framework's `follow_ups` step
(`fact.worker.activities.follow_ups`) always sends the same, through `_notify_filed`: no person files a follow-up.
"""

from urllib.parse import quote

import httpx
from fact.core.activity_contract import APPLY_PROPOSAL, READ_STARTED_TASKS
from fact.core.activity_inputs import NotifyInput
from fact.core.api_paths import api_path
from fact.core.enums import NotificationType
from fact.core.github import GitHubError
from fact.core.logging import bind_run, get_logger
from fact.core.plan_subjects import PlanEnding, SubjectFate
from fact.core.proposal import ApplyProposalInput, ApplyResult, ProposedTask
from fact.core.proposal_apply import TaskWriter, apply
from fact.core.settings import get_settings
from fact.core.started_tasks import (
    STARTED_TASK_ERROR,
    CheckedTasks,
    StartedTasksInput,
    started_input,
    started_refusal,
)
from fact.core.tasks import is_internal
from fact.worker.activities.task_status import TaskStatusActivities
from fact.worker.factory_api import accepted
from fact.worker.github_errors import permanent
from fact.worker.scrubbed_posts import notify_scrubbed
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)

ENDED_BY_API = frozenset({SubjectFate.GOES_ON, SubjectFate.WAITS, SubjectFate.REPLACED})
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

    @activity.defn(name=READ_STARTED_TASKS)
    async def read_started_tasks(self, spec: StartedTasksInput) -> CheckedTasks:
        """Return the runs, not planning runs, started on `spec.keys`, from the API, and which closes are untracked."""
        with bind_run(spec.run_id):
            return await self._started(spec, await self._writer(spec.project) if spec.closes else None)

    async def _started(self, spec: StartedTasksInput, writer: TaskWriter | None) -> CheckedTasks:
        """Read the check's facts; `writer` is the project's task source, needed only when the plan closes tasks."""
        if not spec.keys:
            return CheckedTasks()
        if self._http is None:
            msg = "no API client: which tasks a run has started cannot be read"
            raise ApplicationError(msg, non_retryable=True)
        api_url = (self._settings or get_settings()).api_url
        url = api_path(api_url, f"/projects/{quote(spec.project, safe='')}/started-tasks")
        answer = await self._http.get(url, params=[("key", key) for key in spec.keys])
        response = accepted(f"reading the started tasks of {spec.project}", answer)
        untracked = [key for key in spec.closes if writer is not None and not await writer.tracks(key)]
        return CheckedTasks.model_validate({**response.json(), "untracked": untracked})

    async def _refuse_started(self, spec: ApplyProposalInput, writer: TaskWriter) -> None:
        """Refuse the proposal, before anything is written, for a task it may not edit, close or supersede."""
        asked = started_input(spec.proposal, spec.task_key, spec.run_id, spec.project)
        started = await self._started(asked, writer)
        problem = started_refusal(spec.proposal, spec.task_key, started, spec.run_id, spec.writing_since)
        if problem is not None:
            attempt = activity.info().attempt if activity.in_activity() else 1
            raise ApplicationError(problem, attempt, type=STARTED_TASK_ERROR, non_retryable=True)

    @activity.defn(name=APPLY_PROPOSAL)
    async def apply_proposal(self, spec: ApplyProposalInput) -> ApplyResult:
        with bind_run(spec.run_id):
            writer = await self._writer(spec.project)
            await self._refuse_started(spec, writer)
            api_url = (self._settings or get_settings()).api_url
            try:
                async with notify_scrubbed(self._http, api_url, spec.run_id, "apply_proposal"):
                    result = await apply(
                        writer,
                        spec.proposal,
                        spec.run_id,
                        spec.task_key,
                        idea=spec.idea,
                        human=spec.human,
                        gate=spec.gate,
                        author=spec.author,
                        session_url=spec.session_url,
                    )
            except GitHubError as exc:
                if permanent(exc):
                    raise ApplicationError(str(exc), non_retryable=True) from exc
                raise
            except ValueError as exc:  # a key naming no issue, or a proposal leaving its session's task an idea
                raise ApplicationError(str(exc), non_retryable=True) from exc
            replaced = [result.replaced] if result.replaced else []
            for key in dict.fromkeys([*result.created.values(), *result.edited, *result.closed, *replaced]):
                await self._hydrate(key)
            for key in result.closed:
                await self._post_ending(spec, key, PlanEnding(run_id=spec.run_id, closes=True))
            await self._end_subject(spec)
            if result.dropped_labels:
                log.warning("proposal_labels_dropped", dropped_labels=result.dropped_labels)
            log.info(
                "proposal_applied", created=len(result.created), edited=len(result.edited), closed=len(result.closed)
            )
            if spec.notify:
                await self._notify_filed(spec.run_id, spec.project, spec.proposal.create, result.created)
            return result

    async def _end_subject(self, spec: ApplyProposalInput) -> None:
        """Have the API do what the proposal's subject asks of the session's tracker task beyond the tracker writes."""
        key, subject = spec.task_key, spec.proposal.subject
        if key is None or subject not in ENDED_BY_API or (is_internal(key) and not spec.gate):
            return  # an internal task's gate is answered all the same
        proposal = spec.proposal
        body = PlanEnding(run_id=spec.run_id, subject=subject, answer=proposal.answer, gate_answer=proposal.gate_answer)
        await self._post_ending(spec, key, body)

    async def _post_ending(self, spec: ApplyProposalInput, key: str, body: PlanEnding) -> None:
        if self._http is None:
            msg = f"no API client: what becomes of {key} cannot be done"
            raise ApplicationError(msg, non_retryable=True)
        path = f"/projects/{quote(spec.project, safe='')}/tasks/{quote(key, safe='')}/plan-ending"
        url = api_path((self._settings or get_settings()).api_url, path)
        response = await self._http.post(url, json=body.model_dump(mode="json"))
        accepted(f"what becomes of {key}", response)
        log.info("plan_subject_ended", task_key=key, subject=body.subject, closes=body.closes)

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
        url = api_path((self._settings or get_settings()).api_url, "/notifications")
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
