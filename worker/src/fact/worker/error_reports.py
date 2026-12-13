"""
The workers' errors to Sentry (`docs/spec/10-observability.md`, Errors, monitors and alerts).

`ErrorReportInterceptor`, beside `HeartbeatInterceptor` on every activity worker, makes each activity a span and
reports an exception escaping it, tagged with its `run_id`, project, workflow and activity. An `ApplicationError` is
never one: fact's code raised it on purpose, a failure the workflow expects and handles (a refusal, a step's typed
outcome), not a bug. `WorkflowTaskFailures` reports a workflow task that failed (Temporal logs it at `warning`).

The control worker reports from its settings' DSN (`start_control_reports`). A runner reports to the factory it serves:
it reads the DSN from `GET /api/v1/version`'s `telemetry` unless its `sentry.report_errors` is false
(`start_runner_reports`), and only fact's own bugs: an exception whose innermost in-app frame is a `fact.*` module
(`fact_bug`), never one of a project's code, its commands or its agents.
"""

import asyncio
import logging
import sys
from typing import Any

import httpx
import sentry_sdk
from fact.core.error_reports import Event, Hint, report_errors, reporting
from fact.core.logging import get_logger
from fact.core.settings import Settings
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


async def start_runner_reports(settings: Settings, http: httpx.AsyncClient) -> bool:
    """Start a runner's reports to the DSN the API answers, unless `sentry.report_errors` is false; return whether."""
    if not settings.sentry.report_errors:
        return False
    try:
        response = await http.get(f"{settings.api_url}{VERSION_PATH}")
        response.raise_for_status()
        telemetry = response.json().get("telemetry") or {}
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        log.warning("error_reports_not_started", error=str(exc))  # the runner runs on, unreported
        return False
    dsn, environment = telemetry.get("sentry_dsn"), telemetry.get("sentry_environment")
    if not dsn:
        return False
    if environment:
        settings = settings.model_copy(
            update={"sentry": settings.sentry.model_copy(update={"environment": environment})}
        )
    if not report_errors(settings, dsn=dsn, keep=fact_bug):
        return False
    report_workflow_task_failures()
    return True
