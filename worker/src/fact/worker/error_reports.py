"""
The workers' errors to Sentry (`docs/spec/telemetry.md`, Errors, monitors and alerts).

`ErrorReportInterceptor`, beside `HeartbeatInterceptor` on every activity worker, makes each activity a span and
reports an exception escaping it, tagged with its `run_id`, project, workflow and activity. An `ApplicationError` is
never one: fact's code raised it on purpose, a failure the workflow expects and handles (a refusal, a step's typed
outcome), not a bug. `WorkflowErrors` reports a workflow task that failed (Temporal logs it at `warning`) and an error
of a workflow's code, which ended its run (`fact.sdk.workflow_errors` logs it).

The control worker reports from its settings' DSN (`start_control_reports`). A runner reports to the factory it serves:
unless its `sentry.report_errors` is false, `RunnerReports` reads `GET /api/v1/version`'s `telemetry` every
`upgrade.poll_seconds` (60), as the version follow does, and starts, moves or stops its reports as the DSN answered
does, so a failed read is tried again and a DSN set on the API reaches running runners within a minute. It reports only
fact's own bugs: an exception whose innermost in-app frame is a `fact.*` module or a file of `stock` or of the built-in
workflows (`fact_bug`), never one of a project's code, its commands or its agents. The secrets it scrubs include those
it was given while it runs (`given_held`: its runs' GitHub tokens, a step's harness secrets).
"""

import asyncio
import contextlib
import logging
import sys
from pathlib import Path
from typing import Any

import httpx
import sentry_sdk
from fact.core.config_files import ConfigError
from fact.core.error_reports import Event, Hint, close_error_reports, report_errors, reporting
from fact.core.held_secrets import hold
from fact.core.logging import get_logger
from fact.core.project_extends import FACT_DIR, STOCK, read_extends
from fact.core.settings import Settings
from fact.sdk.workflow_errors import CODE_ERROR_LOG, fact_dir_path
from fact.worker.base_store import TREES_DIR
from fact.worker.bases import COMBINED_DIR
from fact.worker.builtin_loader import BUILTIN_DIR
from fact.worker.run_github import RunGitHub
from sentry_sdk.transport import Transport
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.worker import ActivityInboundInterceptor, ExecuteActivityInput, Interceptor

VERSION_PATH = "/api/v1/version"
# where Temporal logs a failed workflow task, and where a workflow logs (`temporalio.workflow.logger`)
WORKFLOW_LOGGERS = ("temporalio.worker", "temporalio.workflow")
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


class WorkflowErrors(logging.Handler):
    """Report each workflow task failure Temporal logs (nondeterminism) and each workflow code error, with its workflow."""

    def emit(self, record: logging.LogRecord) -> None:
        failed_task = getattr(record, "__temporal_error_identifier", None) == "WorkflowTaskFailure"
        if not (failed_task or getattr(record, CODE_ERROR_LOG, False)) or not record.exc_info:
            return
        details = getattr(record, "temporal_workflow", None) or {}
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("workflow", str(details.get("workflow_type", "")))
            scope.set_tag("workflow_id", str(details.get("workflow_id", "")))
            sentry_sdk.capture_exception(record.exc_info[1])


def report_workflow_errors() -> None:
    """Hand the records of failed workflow tasks and workflow code errors to `WorkflowErrors` (once per process)."""
    for name in WORKFLOW_LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(h, WorkflowErrors) for h in logger.handlers):
            logger.addHandler(WorkflowErrors(logging.WARNING))


def facts_own_file(filename: str) -> bool:
    """
    Whether a `.fact/` code file is fact's: a built-in workflow's, or `stock`'s in a project that has none at its path.

    A project extending a base runs from `<clone>/.git/fact-extends/<version>/.fact/` (`fact.worker.bases`), the two
    trees in one: a file is the base's when the clone's own `.fact/` lacks it.
    """
    inside = fact_dir_path(filename)
    if inside is None:
        return False
    root = Path(filename).parents[inside.count("/")]
    if root.name == BUILTIN_DIR or root.parent.name == TREES_DIR:  # shipped with fact, or fetched (`shipped_folder`)
        return True
    if root.parent.name != COMBINED_DIR:
        return False
    clone = root.parents[2]
    try:
        return not (clone / inside).exists() and read_extends(clone / FACT_DIR) == STOCK
    except ConfigError:
        return False


def innermost_app_frame(event: Event) -> dict[str, Any] | None:
    """
    Return the raised exception's innermost in-app frame; None when it has none.

    In-app: a `fact.*` frame always; any other unless the standard library's or a library installed beside fact.
    """
    values = (event.get("exception") or {}).get("values") or []
    frames = ((values[-1].get("stacktrace") or {}).get("frames") or []) if values else []
    for frame in reversed(frames):
        module = frame.get("module") or ""
        if module == "fact" or module.startswith("fact."):
            return frame
        if frame.get("in_app") is False or module.partition(".")[0] in sys.stdlib_module_names:
            continue
        return frame if module else None
    return None


def fact_bug(event: Event, hint: Hint) -> bool:
    """Tell whether a runner reports an event: an exception, not an outcome, whose innermost in-app frame is fact's."""
    exc_info = hint.get("exc_info")
    if exc_info and isinstance(exc_info[1], OUTCOMES):
        return False
    frame = innermost_app_frame(event)
    if frame is None:
        return False
    module = frame["module"]
    return module == "fact" or module.startswith("fact.") or facts_own_file(frame.get("abs_path") or "")


def start_control_reports(settings: Settings) -> bool:
    """Start the control worker's reports from its settings' DSN; return whether it reports."""
    if not report_errors(settings):
        return False
    report_workflow_errors()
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
        report_workflow_errors()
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
