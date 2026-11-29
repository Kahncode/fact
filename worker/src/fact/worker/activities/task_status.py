"""
`report_status`: tell the task's source about a run event (labels, comments, PR links, closing).

The source is the one the project's `.fact/project.yaml` names, read from the project's local checkout (its path in the
project registry, `fact.worker.registry`), else from the checkout of the version this worker serves (`checkouts`).
Reporting is bookkeeping: a project with neither, or whose source cannot be written yet, is skipped with a log line.

Write-through: once GitHub took an issue's write-backs, the activity asks the API to hydrate the task
(`POST /api/v1/tasks/{key}/hydrate`), so the task mirror has what fact wrote when the activity returns; the worker
never touches the database. A failed hydrate only logs: the task sync catches up.
"""

import asyncio
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote

import httpx
from fact.core.activity_contract import REPORT_STATUS, ReportStatusInput
from fact.core.github import GitHubAppConfigError, GitHubError
from fact.core.logging import bind_run, get_logger
from fact.core.project_config import ConfigError, load_project_config
from fact.core.settings import Settings, get_settings, project_path
from fact.core.tasks import TaskSource, is_issue, source_for
from fact.core.tasks.events import report
from fact.worker.registry import ApiRegistry, Registry, StaticRegistry
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)


def _permanent(exc: GitHubError) -> bool:
    """Tell whether a retry would fail the same way: a 4xx other than 429 (a 403 rate limit is not retried either)."""
    code = exc.status_code or 0
    return 400 <= code < 500 and code != 429  # noqa: PLR2004 - HTTP status classes


API_PREFIX = "/api/v1"


class TaskStatusActivities:
    def __init__(
        self,
        settings: Settings | None = None,
        http_client: httpx.AsyncClient | None = None,
        registry: Registry | None = None,
        checkouts: Mapping[str, Path] | None = None,
    ) -> None:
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
        settings = self._settings or get_settings()
        url = f"{settings.api_url.rstrip('/')}{API_PREFIX}/tasks/{quote(key, safe=':/')}/hydrate"
        try:
            response = await self._http.post(url)
        except httpx.HTTPError as exc:
            log.warning("task_hydrate_failed", task_key=key, error=str(exc))
            return
        if response.is_error:
            log.warning("task_hydrate_failed", task_key=key, status=response.status_code, error=response.text[:300])

    async def _source(self, project: str) -> TaskSource | None:
        settings = self._settings or get_settings()
        ref = await self._registry.get(project)
        local = project_path(ref) if ref else None
        path = local or self._checkouts.get(project)
        if path is None:
            return None
        try:
            config = await asyncio.to_thread(load_project_config, path)
        except ConfigError as exc:
            raise ApplicationError(str(exc), non_retryable=True) from exc
        if local is None and config.task_source.kind == "files":  # file tasks are written in the project's own checkout
            return None
        try:
            return source_for(config, settings, path)
        except GitHubAppConfigError as exc:  # reporting is bookkeeping: skip it rather than retry forever
            log.warning("task_source_unavailable", project=project, error=str(exc))
            return None

    @activity.defn(name=REPORT_STATUS)
    async def report_status(self, spec: ReportStatusInput) -> None:
        with bind_run(spec.run_id):
            source = await self._source(spec.project)
            if source is None:
                log.info("report_status_skipped", project=spec.project, task_key=spec.task_key, task_event=spec.event)
                return
            try:
                await report(source, spec)
            except GitHubError as exc:
                if _permanent(exc):  # no access, no such issue, refused: retrying only delays the run
                    raise ApplicationError(str(exc), non_retryable=True) from exc
                raise
            log.info("task_status_reported", task_key=spec.task_key, task_event=spec.event)
            await self._hydrate(spec.task_key)
