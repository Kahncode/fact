"""
`report_status`: tell the task's source about a run event (labels, comments, PR links, closing).

The source is the one the project's `.fact/project.yaml` names, read from the project's local checkout (its path in the
project registry, `fact.worker.registry`), else from the checkout of the version this worker serves (`checkouts`).
Reporting is bookkeeping: a project with neither, or whose source cannot be written yet, is skipped with a log line.

An internal task (`fact:<project>/<name>`: a scheduled task, or one fact created) has no tracker: its source is its row
in the task mirror, so its labels and its closing are written through the API (`POST /api/v1/tasks/{key}/labels` and
`/close`, `ApiInternalTasks`; the API leaves a scheduled task open) and its other write-backs do nothing
(`fact.core.tasks.internal`).

Write-through: once GitHub took an issue's write-backs, the activity asks the API to hydrate the task
(`POST /api/v1/tasks/{key}/hydrate`), so the task mirror has what fact wrote when the activity returns; the worker
never touches the database. A failed hydrate only logs: the task sync catches up.

A secret the GitHub client scrubbed from a comment or a label it wrote sends one `secret_scrubbed` per run and event,
keyed `<run id>:secret_scrubbed:report_status:<event>` (`fact.worker.scrubbed_posts.notify_scrubbed`).

Every write of an event may be retried: each comment carries its run event's marker (`fact.core.tasks.events.run_marker`),
so a retry after the comment posted does not post it twice. A GitHub rate limit (a secondary one is a 403) is retried, no
sooner than GitHub's `Retry-After` (or the reset time); any other 4xx is final.
"""

import asyncio
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote

import httpx
from fact.core.activity_contract import REPORT_STATUS
from fact.core.activity_inputs import ReportStatusInput
from fact.core.config_files import ConfigError
from fact.core.factory_project import is_factory
from fact.core.github import GitHubAccess, GitHubAppConfigError, GitHubError
from fact.core.logging import bind_run, get_logger
from fact.core.project_config import load_project_config
from fact.core.settings import Settings, get_settings, project_path
from fact.core.tasks import InternalTask, InternalTaskSource, TaskSource, is_internal, is_issue, source_for
from fact.core.tasks.events import report
from fact.worker.registry import ApiRegistry, Registry, StaticRegistry
from fact.worker.scrubbed_posts import notify_scrubbed
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)


def permanent(exc: GitHubError) -> bool:
    """Tell whether a retry would fail the same way: a 4xx other than 429 and a rate limit (`GitHubError.rate_limited`)."""
    if exc.rate_limited:
        return False
    code = exc.status_code or 0
    return 400 <= code < 500 and code != 429  # noqa: PLR2004 - HTTP status classes


API_PREFIX = "/api/v1"


def _task_url(settings: Settings, key: str, action: str) -> str:
    return f"{settings.api_url.rstrip('/')}{API_PREFIX}/tasks/{quote(key, safe=':/')}/{action}"


class ApiInternalTasks:
    """`InternalTasks` through the API: the worker writes an internal task's labels, and never reads it."""

    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        self._http = http
        self._settings = settings

    async def read(self, key: str) -> InternalTask | None:
        msg = f"the worker only reports {key}'s events: read it from the API"
        raise NotImplementedError(msg)

    async def set_labels(self, key: str, add: list[str], remove: list[str]) -> None:
        await self._post(key, "labels", {"add": add, "remove": remove})

    async def close(self, key: str, reason: str) -> None:
        await self._post(key, "close", {"reason": reason})

    async def _post(self, key: str, action: str, body: dict[str, object]) -> None:
        response = await self._http.post(_task_url(self._settings, key, action), json=body)
        if response.status_code == 404:  # noqa: PLR2004 - its row went meanwhile (a schedule's file): nothing to write
            log.info("internal_task_gone", task_key=key, action=action)
            return
        response.raise_for_status()


class TaskStatusActivities:
    def __init__(
        self,
        settings: Settings | None = None,
        http_client: httpx.AsyncClient | None = None,
        registry: Registry | None = None,
        checkouts: Mapping[str, Path] | None = None,
        *,
        github: GitHubAccess | None = None,
    ) -> None:
        """`github`: the access a task source on GitHub writes with (a project run's own); None: the process's App."""
        self._github = github
        self._settings = settings
        self._checkouts = dict(checkouts or {})  # project -> the checkout of the version this worker serves
        self._http = http_client  # None: no write-through (tests without an API)
        if registry is None:  # the API's, once there is one; else no project is known
            api_url = (settings or get_settings()).api_url
            registry = ApiRegistry(http_client, api_url) if http_client is not None else StaticRegistry()
        self._registry = registry

    async def _hydrate(self, key: str) -> None:
        """Ask the API to re-read the task into the mirror; best effort."""
        if self._http is None or not is_issue(key):
            return
        url = _task_url(self._settings or get_settings(), key, "hydrate")
        try:
            response = await self._http.post(url)
        except httpx.HTTPError as exc:
            log.warning("task_hydrate_failed", task_key=key, error=str(exc))
            return
        if response.is_error:
            log.warning("task_hydrate_failed", task_key=key, status=response.status_code, error=response.text[:300])

    async def _source(self, project: str, key: str) -> TaskSource | None:
        if is_internal(key):  # its row is its source: written through the API
            settings = self._settings or get_settings()
            return InternalTaskSource(ApiInternalTasks(self._http, settings)) if self._http is not None else None
        return await self._project_source(project)

    async def _project_source(self, project: str) -> TaskSource | None:
        """Return the task source the project's `.fact/project.yaml` names; None when it cannot be written from here."""
        settings = self._settings or get_settings()
        ref = await self._registry.get(project)
        path = (project_path(ref) if ref else None) or self._checkouts.get(project)
        if path is None:
            return None
        try:
            config = await asyncio.to_thread(load_project_config, path, factory=is_factory(project))
        except ConfigError as exc:
            raise ApplicationError(str(exc), non_retryable=True) from exc
        try:
            return source_for(config, settings, app=self._github)
        except GitHubAppConfigError as exc:  # reporting is bookkeeping: skip it rather than retry forever
            log.warning("task_source_unavailable", project=project, error=str(exc))
            return None

    @activity.defn(name=REPORT_STATUS)
    async def report_status(self, spec: ReportStatusInput) -> None:
        with bind_run(spec.run_id):
            source = await self._source(spec.project, spec.task_key)
            if source is None:
                log.info("report_status_skipped", project=spec.project, task_key=spec.task_key, task_event=spec.event)
                return
            api_url = (self._settings or get_settings()).api_url
            try:
                async with notify_scrubbed(self._http, api_url, spec.run_id, f"report_status:{spec.event}"):
                    await report(source, spec)
            except GitHubError as exc:
                if permanent(exc):  # no access, no such issue, refused: retrying only delays the run
                    raise ApplicationError(str(exc), non_retryable=True) from exc
                if exc.rate_limited and (delay := exc.retry_delay()) is not None:  # Temporal waits at least that long
                    log.warning("report_status_rate_limited", task_key=spec.task_key, retry_in_s=delay.total_seconds())
                    raise ApplicationError(str(exc), next_retry_delay=delay) from exc
                raise
            log.info("task_status_reported", task_key=spec.task_key, task_event=spec.event)
            await self._hydrate(spec.task_key)
