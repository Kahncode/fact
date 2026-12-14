"""
The workers' errors to Sentry (`docs/spec/10-observability.md`, Errors, monitors and alerts).

`ErrorReportInterceptor`, beside `HeartbeatInterceptor` on every activity worker, makes each activity a span and
reports an exception escaping it, tagged with its `run_id`, project, workflow and activity. An `ApplicationError` is
never one: fact's code raised it on purpose, a failure the workflow expects and handles (a refusal, a step's typed
outcome), not a bug. `WorkflowTaskFailures` reports a workflow task that failed (Temporal logs it at `warning`).

The control worker reports from its settings' DSN (`start_control_reports`). A runner reports to the factory it serves:
unless its `sentry.report_errors` is false, `RunnerReports` reads `GET /api/v1/version`'s `telemetry` every
`upgrade.poll_seconds` (60), as the version follow does, and starts, moves or stops its reports as the DSN answered
does, so a failed read is tried again and a DSN set on the API reaches running runners within a minute. It reports only
fact's own bugs: an exception whose innermost in-app frame is a `fact.*` module (`fact_bug`), never one of a project's
code, its commands or its agents. The secrets it scrubs include those it was given while it runs (`given_held`: its
runs' GitHub tokens, a step's harness secrets).
"""

import asyncio
import contextlib
import logging
import sys
from typing import Any

import httpx
import sentry_sdk
from fact.core.error_reports import Event, Hint, close_error_reports, report_errors, reporting
from fact.core.held_secrets import hold
from fact.core.logging import get_logger
from fact.core.settings import Settings
from fact.worker.run_github import RunGitHub
from sentry_sdk.transport import Transport
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.worker import ActivityInboundInterceptor, ExecuteActivityInput, Interceptor

VERSION_PATH = "/api/v1/version"
TEMPORAL_LOGGER = "temporalio.worker"  # where Temporal logs a failed workflow task
OUTCOMES = (ApplicationError, asyncio.CancelledError)  # raised on purpose, or a stop: never a bug report

log = get_logger(__name__)


class _Inbound(ActivityInboundInterceptor):
    def __init__(self, nxt: ActivityInboundInterceptor, project: str) -> None:
        super().__init__(nxt)
        self._project = project

    async def execute_activity(self, input: ExecuteActivityInput) -> Any:  # noqa: A002, ANN401 - Temporal's signature
        if not reporting():
            return await super().execute_activity(input)
        info = activity.info()
        run_id = getattr(input.args[0], "run_id", None) if input.args else None
        tags = {"project": self._project, "workflow": info.workflow_type or "", "activity": info.activity_type}
        tags |= {"run_id": str(run_id)} if run_id else {}
        with sentry_sdk.start_span(name=f"activity {info.activity_type}", attributes=tags):
            try:
                return await super().execute_activity(input)
            except OUTCOMES:
                raise
            except Exception as exc:
                with sentry_sdk.new_scope() as scope:
                    scope.set_tags(tags)
                    sentry_sdk.capture_exception(exc)
                raise


class ErrorReportInterceptor(Interceptor):
    """Report an exception escaping an activity of `project`'s version, and trace each activity as a span."""

    def __init__(self, project: str) -> None:
        self._project = project

    def intercept_activity(self, next: ActivityInboundInterceptor) -> ActivityInboundInterceptor:  # noqa: A002
        return _Inbound(next, self._project)


class WorkflowTaskFailures(logging.Handler):
    """Report each workflow task failure Temporal logs (a bug in workflow code, nondeterminism), with its workflow."""

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(record, "__temporal_error_identifier", None) != "WorkflowTaskFailure" or not record.exc_info:
            return
        details = getattr(record, "temporal_workflow", None) or {}
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("workflow", str(details.get("workflow_type", "")))
            scope.set_tag("workflow_id", str(details.get("workflow_id", "")))
            sentry_sdk.capture_exception(record.exc_info[1])


def report_workflow_task_failures() -> None:
    """Hand Temporal's failed workflow task records to `WorkflowTaskFailures` (once per process)."""
    logger = logging.getLogger(TEMPORAL_LOGGER)
    if not any(isinstance(h, WorkflowTaskFailures) for h in logger.handlers):
        logger.addHandler(WorkflowTaskFailures(logging.WARNING))


def innermost_app_module(event: Event) -> str | None:
    """
    Return the module of the raised exception's innermost in-app frame; None when it has none.

    In-app: a `fact.*` frame always; any other unless the standard library's or a library installed beside fact.
    """
    values = (event.get("exception") or {}).get("values") or []
    frames = ((values[-1].get("stacktrace") or {}).get("frames") or []) if values else []
    for frame in reversed(frames):
        module = frame.get("module") or ""
        if module == "fact" or module.startswith("fact."):
            return module
        if frame.get("in_app") is False or module.partition(".")[0] in sys.stdlib_module_names:
            continue
        return module or None
    return None


def fact_bug(event: Event, hint: Hint) -> bool:
    """Tell whether a runner reports an event: an exception, not an outcome, whose innermost in-app frame is fact's."""
    exc_info = hint.get("exc_info")
    if exc_info and isinstance(exc_info[1], OUTCOMES):
        return False
    module = innermost_app_module(event) or ""
    return module == "fact" or module.startswith("fact.")


def start_control_reports(settings: Settings) -> bool:
    """Start the control worker's reports from its settings' DSN; return whether it reports."""
    if not report_errors(settings):
        return False
    report_workflow_task_failures()
    return True


class RunnerReports:
    """
    A runner's reports, following the DSN `GET /api/v1/version` answers (`telemetry`) at each `check`.

    Started at the first answer with a DSN, started again on another DSN or environment, stopped when the answer has
    none; a failed read changes nothing and is tried at the next check. Off for good with `sentry.report_errors: false`.
    """

    def __init__(self, settings: Settings, http: httpx.AsyncClient, transport: Transport | None = None) -> None:
        self._settings, self._http, self._transport = settings, http, transport
        self._current: tuple[str, str | None] | None = None  # the DSN and environment it reports to

    @property
    def on(self) -> bool:
        return self._current is not None

    async def check(self) -> bool:
        """Read the API's telemetry and follow it; return whether the runner reports now."""
        if not self._settings.sentry.report_errors:
            return False
        try:
            response = await self._http.get(f"{self._settings.api_url}{VERSION_PATH}")
            response.raise_for_status()
            telemetry = response.json().get("telemetry") or {}
            wanted = (telemetry.get("sentry_dsn"), telemetry.get("sentry_environment"))
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            log.warning("error_reports_not_read", error=str(exc))  # tried again at the next check
            return self.on
        if wanted == self._current or (not wanted[0] and self._current is None):
            return self.on
        if self._current is not None:
            close_error_reports()
            self._current = None
        if wanted[0] and self._start(wanted[0], wanted[1]):
            self._current = (wanted[0], wanted[1])
        log.info("error_reports_changed", on=self.on)
        return self.on

    def _start(self, dsn: str, environment: str | None) -> bool:
        settings = self._settings
        if environment:
            settings = settings.model_copy(
                update={"sentry": settings.sentry.model_copy(update={"environment": environment})}
            )
        if not report_errors(settings, dsn=dsn, keep=fact_bug, transport=self._transport):
            return False
        report_workflow_task_failures()
        return True

    async def run(self) -> None:
        """Check again every `upgrade.poll_seconds` until cancelled (never with `sentry.report_errors: false`)."""
        if not self._settings.sentry.report_errors:
            return
        while True:
            await asyncio.sleep(self._settings.upgrade.poll_seconds)
            await self.check()


async def start_runner_reports(
    settings: Settings, http: httpx.AsyncClient, stack: contextlib.AsyncExitStack, run_github: RunGitHub | None
) -> None:
    """
    Report a runner's fact bugs unless turned off, following the API's DSN at once and then every minute.

    The GitHub tokens `run_github` hands out are scrubbed from an event too; `stack` stops both with the runner.
    """
    if run_github is not None:
        stack.callback(hold(run_github.held))
    reports = RunnerReports(settings, http)
    await reports.check()
    following = asyncio.get_running_loop().create_task(reports.run())

    async def stop() -> None:
        following.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await following

    stack.push_async_callback(stop)
