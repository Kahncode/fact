"""
`file_follow_ups`: the framework's `follow_ups` step, filing what a run's agents left for later (`fact.core.follow_ups`).

It writes what the `dedupe` session decided (`fact.sdk.follow_up_dedupe`): the new follow-ups as one idea holding them
all (`FileFollowUpsInput` refuses anything else), through the project's task source as `apply_proposal` does
(`fact.core.proposal_apply.apply`), idempotent by the proposal's marker; then each `adds_to` as a section appended to
that idea's body, idempotent by the section's marker (a body already holding it is left alone, so a retry appends
nothing twice); then hydrates what it wrote. It is reported as the `follow_ups` step with what it created (by ref, and
its key as `tasks.created`, which the step panel lists), the ideas it appended to (`appended`, and `tasks.edited`), the
follow-ups an open task covers (`covered`: title to the task's key and why) and the answers that were not valid
follow-ups (`rejected`) in its outputs; with nothing to write it only lists them. The `dedupe` session's problem
(`dedupe_warning`: it failed, or some of its decisions were refused) is part of the step's warning.
Once created, the idea sends one `task_filed` notification (`POST /api/v1/notifications`), since no person files a
follow-up: about that task, keyed `<run id>:task_filed:<task key>`, so a retry sends no second one; best effort, a
failure logs and never changes the step.
An append sends nothing.
The same proposal holds a human task per new human action (`human`: `type:human`, `fact:needs-human`, blocked by the
run's task, idempotent by its marker): listed in the outputs' `human_actions` (title to key), with those an open task
covers (`covered_actions`) and the answers that were not valid human actions (`rejected_actions`, a warning). A human
task sends no `task_filed`: its `task_held` comes when it is due. Filing is bookkeeping: a failure to create or append is the step's `warning`, never an
error, so it never fails the run.

`read_open_tasks` reads the project's open ideas, planned, ready and human tasks from the API's mirror
(`GET /api/v1/projects/{project}/open-tasks`) for the `dedupe` session; a failure fails the activity, and the step
then files every follow-up as new.
"""

from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote

import httpx
from fact.core.activity_contract import FILE_FOLLOW_UPS, READ_OPEN_TASKS
from fact.core.activity_inputs import NotifyInput
from fact.core.api_paths import api_path
from fact.core.enums import NotificationType, StepExecutor, StepOutcome
from fact.core.follow_ups import FileFollowUpsInput, FileFollowUpsResult, FollowUpAppend, OpenTasks, OpenTasksInput
from fact.core.github import GitHubAccess
from fact.core.logging import bind_run, get_logger
from fact.core.proposal import ProposedTask
from fact.core.proposal_apply import TaskWriter, apply
from fact.core.settings import Settings, get_settings
from fact.worker.activities.apply_proposal import ApplyProposalActivities
from fact.worker.factory_api import accepted
from fact.worker.registry import Registry
from fact.worker.reporting import StepReporter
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


class FollowUpActivities(ApplyProposalActivities):
    """`apply_proposal`'s way to the task source, reported as a step of its own."""

    def __init__(  # noqa: PLR0913 - what the activities are built from
        self,
        reporter: StepReporter,
        settings: Settings | None = None,
        http_client: httpx.AsyncClient | None = None,
        registry: Registry | None = None,
        checkouts: Mapping[str, Path] | None = None,
        *,
        github: GitHubAccess | None = None,
    ) -> None:
        super().__init__(settings, http_client, registry, checkouts, github=github)
        self._reporter = reporter

    @activity.defn(name=READ_OPEN_TASKS)
    async def read_open_tasks(self, spec: OpenTasksInput) -> OpenTasks:
        """Return the project's open ideas, planned, ready and human tasks from the API's mirror."""
        with bind_run(spec.run_id):
            if self._http is None:
                msg = "no API client: the open tasks cannot be read"
                raise ApplicationError(msg, non_retryable=True)
            api_url = (self._settings or get_settings()).api_url
            url = api_path(api_url, f"/projects/{quote(spec.project, safe='')}/open-tasks")
            response = accepted(f"reading the open tasks of {spec.project}", await self._http.get(url))
            return OpenTasks.model_validate(response.json())

    @activity.defn(name=FILE_FOLLOW_UPS)
    async def file_follow_ups(self, spec: FileFollowUpsInput) -> FileFollowUpsResult:
        with bind_run(spec.run_id):
            tasks = spec.proposal.create if spec.proposal is not None else []
            ideas = [task for task in tasks if not task.human]  # a human task sends no `task_filed`
            inputs = {
                "follow_ups": [task.title for task in ideas],
                "human_actions": [task.title for task in tasks if task.human],
                "adds_to": {a.title: a.key for a in spec.appends},
                "covered": [c.title for c in spec.covered],
                "rejected": spec.rejected,
                "covered_actions": [c.title for c in spec.covered_actions],
                "rejected_actions": spec.rejected_actions,
            }
            reporting = self._reporter.step(
                spec.run_id, spec.stage_id, StepExecutor.GITHUB, spec.attempt, inputs=inputs
            )
            async with reporting as step:
                created, problem = await self._create(spec)
                filed = {task.ref: created[task.ref] for task in ideas if task.ref in created}
                await self._notify_filed(spec.run_id, spec.project, ideas, filed)
                appended, not_appended = await self._append(spec)
                problems = _problems(spec, [p for p in (problem, not_appended) if p])
                for line in problems:
                    step.log(line)
                warning = "; ".join(problems) or None
                outputs = _outputs(spec, created, appended, warning)
                step.finish(StepOutcome.PASSED, _summary(spec, created, appended), outputs=outputs)
            log.info("follow_ups_filed", created=len(created), appended=len(appended), warning=warning)
            return FileFollowUpsResult(created=created, appended=appended, warning=warning)

    async def _create(self, spec: FileFollowUpsInput) -> tuple[dict[str, str], str | None]:
        """Write the follow-up idea; return its key by ref and what went wrong: why it was not created."""
        if spec.proposal is None:
            return {}, None
        try:
            writer = await self._writer(spec.project)
            result = await apply(writer, spec.proposal, spec.run_id)
        except Exception as exc:  # noqa: BLE001 - filing is bookkeeping: whatever failed is the step's warning
            log.warning("follow_ups_not_created", error=str(exc))
            return {}, f"the follow-ups and human tasks could not be created: {exc}"
        for key in result.created.values():
            await self._hydrate(key)
        return result.created, result.dropped_text()

    async def _append(self, spec: FileFollowUpsInput) -> tuple[list[str], str | None]:
        """Append each section to its idea's body, once; return the ideas appended to and what could not be."""
        if not spec.appends:
            return [], None
        appended: list[str] = []
        failed: list[str] = []
        try:
            writer = await self._writer(spec.project)
        except Exception as exc:  # noqa: BLE001 - bookkeeping: whatever failed is the step's warning
            return [], f"the follow-ups could not be appended to their ideas: {exc}"
        for append in spec.appends:
            try:
                await _append_section(writer, append)
            except Exception as exc:  # noqa: BLE001 - one idea that cannot be written leaves the others
                log.warning("follow_up_not_appended", task_key=append.key, error=str(exc))
                failed.append(f"{append.title} to {append.key} ({exc})")
                continue
            if append.key not in appended:
                appended.append(append.key)
        for key in appended:
            await self._hydrate(key)
        problem = f"{len(failed)} follow-ups could not be appended: " + "; ".join(failed) if failed else None
        return appended, problem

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


async def _append_section(writer: TaskWriter, append: FollowUpAppend) -> None:
    """Append the section to the idea's body unless it holds the section's marker already (an earlier attempt's)."""
    body = await writer.read_body(append.key)
    if append.marker in body:
        return
    await writer.edit(append.key, body=f"{body.rstrip()}\n\n{append.section.strip()}\n")


def _outputs(
    spec: FileFollowUpsInput, created: dict[str, str], appended: list[str], warning: str | None
) -> dict[str, object]:
    humans = [task for task in (spec.proposal.create if spec.proposal is not None else []) if task.human]
    outputs: dict[str, object] = {
        "created": created,
        "appended": appended,
        "covered": {c.title: {"key": c.key, "why": c.why} for c in spec.covered},
        "rejected": spec.rejected,
        "human_actions": {task.title: created[task.ref] for task in humans if task.ref in created},
        "covered_actions": {c.title: {"key": c.key, "why": c.why} for c in spec.covered_actions},
        "rejected_actions": spec.rejected_actions,
    }
    if created or appended:  # as a proposal's are recorded on its step: the step panel's Tasks
        outputs["tasks"] = {"created": list(created.values()), "edited": appended}
    if warning is not None:
        outputs["warning"] = warning
    return outputs


def _problems(spec: FileFollowUpsInput, found: list[str]) -> list[str]:
    problems = [spec.dedupe_warning] if spec.dedupe_warning else []
    problems += found
    if spec.rejected:
        problems.append(f"{len(spec.rejected)} answers were not valid follow-ups: " + "; ".join(spec.rejected))
    if spec.rejected_actions:
        refused = "; ".join(spec.rejected_actions)
        problems.append(f"{len(spec.rejected_actions)} answers were not valid human actions: {refused}")
    return problems


def _summary(spec: FileFollowUpsInput, created: dict[str, str], appended: list[str]) -> str:
    tasks = spec.proposal.create if spec.proposal is not None else []
    ideas = [created[t.ref] for t in tasks if not t.human and t.ref in created]
    humans = [created[t.ref] for t in tasks if t.human and t.ref in created]
    parts = [f"Filed the follow-ups as {', '.join(ideas)}."] if ideas else []
    if humans:
        parts.append(f"Filed the human tasks {', '.join(humans)}.")
    if appended:
        parts.append(f"Added to {', '.join(appended)}.")
    if covered := len(spec.covered) + len(spec.covered_actions):
        parts.append(f"{covered} already covered by open tasks.")
    return " ".join(parts) or "No follow-up filed."
