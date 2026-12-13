"""fact's errors to Sentry: nothing without a DSN; what leaves is a bug's exception, tagged and scrubbed."""

import logging
from collections.abc import Iterator

import pytest
import sentry_sdk
import structlog
from fact.core.error_monitors import SYNC_MONITOR, monitored_pass
from fact.core.error_reports import before_send, init_error_reports, report_errors
from fact.core.logging import QUIET_LIBRARIES, bind_run, configure_logging, get_logger
from fact.core.secrets import MARKER
from fact.core.settings import Settings
from sentry_stub import reporting

SECRET = "s3cr3t-pool-token-value"  # noqa: S105 - a held secret's stand-in


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:], root.level = handlers, level
    for name in QUIET_LIBRARIES:
        logging.getLogger(name).setLevel(logging.NOTSET)
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


def _fail(token: str) -> None:
    msg = f"could not use {token}"
    raise ValueError(msg)


def test_without_a_dsn_no_client_is_set_up() -> None:
    settings = Settings()
    assert settings.sentry.dsn is None
    assert not report_errors(settings)
    assert not init_error_reports(None, environment="test", held=dict)
    assert not sentry_sdk.get_client().is_active()


def test_an_error_line_with_an_exception_is_one_event_tagged_and_scrubbed() -> None:
    configure_logging("production")
    log = get_logger("fact.test")
    with reporting(held=lambda: {"pool token": SECRET}) as sent:
        logging.getLogger("fact.lib").info("calling with %s", SECRET)  # a breadcrumb
        log.info("request_completed", http_request={"body": {"note": "private"}})
        log.error("no_exception_here")  # not a bug report
        with bind_run("run-1"):
            try:
                _fail(SECRET)
            except ValueError as exc:
                log.error("step_failed", project="acme", exc_info=exc)  # noqa: TRY400

    (event,) = sent.events
    assert event["tags"]["run_id"] == "run-1"
    assert event["tags"]["project"] == "acme"
    (value,) = event["exception"]["values"]
    assert value["value"] == f"could not use {MARKER}"
    assert all("vars" not in frame for frame in value["stacktrace"]["frames"])
    crumbs = [c.get("message") for c in event["breadcrumbs"]["values"]]
    assert f"calling with {MARKER}" in crumbs
    assert "request_completed" in crumbs  # a structlog line's name alone, never its fields
    assert SECRET not in str(event)
    assert all("private" not in str(c.get("data")) for c in event["breadcrumbs"]["values"])


def test_an_event_keeps_no_request_content() -> None:
    event = {
        "exception": {"values": [{"type": "ValueError", "value": SECRET}]},
        "request": {"method": "POST", "url": "/api/v1/x", "data": {"a": 1}, "headers": {"a": "b"}, "cookies": "c"},
        "extra": {"body": "private"},
    }

    sent = before_send(lambda: {"token": SECRET}, None, event, {})

    assert sent is not None
    assert sent["request"] == {"method": "POST", "url": "/api/v1/x"}
    assert "extra" not in sent
    assert sent["exception"]["values"][0]["value"] == MARKER


async def test_a_pass_checks_in_progress_then_ok_or_error() -> None:
    with reporting() as sent:
        async with monitored_pass():
            pass
        with pytest.raises(RuntimeError):
            async with monitored_pass():
                raise RuntimeError

    statuses = [(c["monitor_slug"], c["status"]) for c in sent.check_ins]
    assert statuses == [(SYNC_MONITOR, s) for s in ("in_progress", "ok", "in_progress", "error")]
    first, ok = sent.check_ins[:2]
    assert ok["check_in_id"] == first["check_in_id"]
    assert first["monitor_config"]["checkin_margin"] == 10  # noqa: PLR2004
