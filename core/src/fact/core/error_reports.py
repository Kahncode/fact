"""
fact's own errors to Sentry (`docs/spec/telemetry.md`, Errors, monitors and alerts).

`init_error_reports` starts the Sentry SDK once at a process's start (the API, the task sync, a
runner) when a DSN is given, and does nothing without one: dev, tests and self-hosted factories send nothing. What
leaves is the exception's type, message and stack trace, the tags (`TAGS`) and the breadcrumbs of the log lines before
it: no local variables, no request or response bodies, cookies, headers or user (`DATA_COLLECTION`), and every string
of an event and of a breadcrumb passes the scrubber over the secrets the process holds (`fact.core.secrets.scrub_held`).

structlog `error` lines with an exception are reported by `report_log_event`, a processor of `fact.core.logging`'s
chain, with their bound `run_id`, `request_id`, project and workflow as tags; a stdlib `error` record with an
exception (uvicorn's, a library's) by Sentry's logging integration. An event with no exception is never sent.
"""

import logging
import sys
from collections.abc import Callable, Generator, Mapping, MutableMapping
from contextlib import contextmanager
from functools import partial
from typing import Any

import sentry_sdk
from fact.core.factory_sha import UNKNOWN, factory_sha
from fact.core.held_secrets import given_held, process_held
from fact.core.secrets import Held, scrub_held
from fact.core.settings import Settings
from fact.core.version import VERSION
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.traces import new_trace
from sentry_sdk.transport import Transport
from sentry_sdk.types import Breadcrumb, BreadcrumbHint, DataCollectionUserOptions, Event, Hint, SamplingContext

type Keep = Callable[[Event, Hint], bool]  # False: the event is dropped (a runner's filter)

TAGS = ("run_id", "step_id", "request_id", "project", "workflow", "activity")
_REQUEST_KEPT = ("method", "url")  # of an event's request, all that leaves: no body, query, cookies or headers

# What integrations may collect: nothing of a person, a request's content or a frame's variables
DATA_COLLECTION: DataCollectionUserOptions = {
    "user_info": False,  # `send_default_pii` off
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "off"}},
    "http_bodies": [],
    "url_query_params": {"mode": "off"},
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
    "database_query_data": False,
    "stack_frame_variables": False,  # `include_local_variables` off
}


def release() -> str:
    """Return the release events carry: fact's version and, when known, the factory SHA it runs."""
    sha = factory_sha()
    return f"fact@{VERSION}" + (f"+{sha[:12]}" if sha != UNKNOWN else "")


def init_error_reports(  # noqa: PLR0913 - every option is keyword-only
    dsn: str | None,
    *,
    environment: str,
    held: Callable[[], Held],
    traces_sample_rate: float = 0.0,
    only_trace: str | None = None,
    keep: Keep | None = None,
    transport: Transport | None = None,
) -> bool:
    """
    Start Sentry for this process when `dsn` is set; return whether it did. Call once, after `configure_logging`.

    `held` returns the secrets the process holds when an event leaves (a runner's change). `keep` drops the events it
    returns False for (a runner reports only fact's own bugs). `only_trace` names the one trace the process starts
    (`trace`): without it Sentry makes a trace of every query run outside one. `transport` replaces the network (tests).
    """
    if not dsn:
        return False
    sentry_sdk.init(
        dsn=dsn,
        release=release(),
        environment=environment,
        data_collection=DATA_COLLECTION,
        traces_sample_rate=traces_sample_rate or None,  # 0: no tracing at all
        traces_sampler=partial(_sample, only_trace, traces_sample_rate) if only_trace and traces_sample_rate else None,
        integrations=[LoggingIntegration(level=None, event_level=logging.ERROR, breadcrumb_level=logging.INFO)],
        in_app_include=["fact"],
        trace_propagation_targets=[],  # no trace headers on calls out (GitHub, a model's API)
        before_send=partial(before_send, held, keep),
        before_breadcrumb=partial(before_breadcrumb, held),
        transport=transport,
        auto_session_tracking=False,
    )
    return True


def report_errors(
    settings: Settings,
    *,
    dsn: str | None = None,
    keep: Keep | None = None,
    only_trace: str | None = None,
    transport: Transport | None = None,
) -> bool:
    """
    Start Sentry from the settings' `sentry` section (the API, the task sync); return whether it did.

    `dsn` replaces `sentry.dsn` (a runner's, the one the API answered); the environment is `sentry.environment`, else
    the factory's `env`; the secrets scrubbed are those the settings hold (`process_held`) and those the process was
    given since it started (`given_held`: a runner's GitHub tokens, a step's harness secrets). `transport`: tests.
    """
    return init_error_reports(
        dsn or settings.sentry.dsn,
        environment=settings.sentry.environment or settings.env.value,
        held=lambda: process_held(settings) | given_held(),
        traces_sample_rate=settings.sentry.traces_sample_rate,
        only_trace=only_trace,
        keep=keep,
        transport=transport,
    )


def close_error_reports() -> None:
    """Flush and stop the client `init_error_reports` started (tests, and a process that ends)."""
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)


def reporting() -> bool:
    """Whether this process reports to Sentry."""
    return sentry_sdk.get_client().is_active()


def _sample(only: str, rate: float, context: SamplingContext) -> float:
    """Return the share of a trace's starts that is kept: `rate` of those named `only`, none of any other."""
    return rate if context["transaction_context"]["name"] == only else 0.0


@contextmanager
def trace(name: str, **attributes: str) -> Generator[None]:
    """
    Make the block one trace of its own, what it queries and calls its spans; nothing without Sentry.

    The trace is new each time: Sentry decides on a trace's id whether to keep it, so blocks sharing the process's one
    would be all kept or all dropped. It has no parent: tasks share the scope of the one that created them, so a query
    another task runs outside any trace can be the current span, and a block under it would be dropped with it.
    """
    with sentry_sdk.isolation_scope():
        new_trace()
        with sentry_sdk.start_span(name=name, attributes=attributes, parent_span=None):
            yield


def before_send(held: Callable[[], Held], keep: Keep | None, event: Event, hint: Hint) -> Event | None:
    """Drop what is not a fact bug with an exception, strip what never leaves, scrub every string of what does."""
    record = hint.get("log_record")
    if record is not None and isinstance(record.msg, Mapping):
        return None  # a structlog line: `report_log_event` already reported it, with its exception and tags
    if not event.get("exception"):
        return None  # an `error` line without an exception is no bug report
    if keep is not None and not keep(event, hint):
        return None
    _strip(event)
    return scrub(event, held())


def before_breadcrumb(held: Callable[[], Held], crumb: Breadcrumb, hint: BreadcrumbHint) -> Breadcrumb | None:
    """Keep a log line's breadcrumb to its event name alone (never its fields: bodies, URLs), scrubbed."""
    record = hint.get("log_record")
    if record is not None and isinstance(record.msg, Mapping):
        crumb["message"] = str(record.msg.get("event", ""))
        crumb["data"] = {}
    return scrub(crumb, held())


def _strip(event: Event) -> None:
    request = event.get("request")
    if isinstance(request, dict):
        event["request"] = {k: v for k, v in request.items() if k in _REQUEST_KEPT}
    event.pop("extra", None)
    event.pop("user", None)
    for value in (event.get("exception") or {}).get("values") or []:
        for frame in (value.get("stacktrace") or {}).get("frames") or []:
            frame.pop("vars", None)


def scrub(value: Any, held: Held) -> Any:  # noqa: ANN401 - any JSON-like value of an event
    """Return `value` with every held secret in each of its strings replaced (`scrub_held`), keys included."""
    if isinstance(value, str):
        return scrub_held(value, held)
    if isinstance(value, MutableMapping):
        return {scrub(k, held): scrub(v, held) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [scrub(v, held) for v in value]
    return value


def report_log_event(_logger: Any, method: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:  # noqa: ANN401
    """
    Structlog processor: report an `error` (or worse) line with an exception, its bound context as tags.

    Placed before the exception is rendered, so Sentry gets the exception itself; a no-op when Sentry is off.
    """
    if method not in ("error", "exception", "critical") or "_record" in event_dict or not reporting():
        return event_dict
    exc = _exception(event_dict.get("exc_info"))
    if exc is None:
        return event_dict
    with sentry_sdk.new_scope() as scope:
        for key in TAGS:
            if event_dict.get(key) is not None:
                scope.set_tag(key, str(event_dict[key]))
        scope.set_tag("log_event", str(event_dict.get("event", "")))
        sentry_sdk.capture_exception(exc)
    return event_dict


def _exception(exc_info: Any) -> BaseException | None:  # noqa: ANN401 - structlog's `exc_info` takes several forms
    if isinstance(exc_info, BaseException):
        return exc_info
    if isinstance(exc_info, tuple) and len(exc_info) == 3:  # noqa: PLR2004 - `sys.exc_info()`'s shape
        return exc_info[1]
    return sys.exc_info()[1] if exc_info is True else None
