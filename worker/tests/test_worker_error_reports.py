"""The workers' errors to Sentry: an activity's escaping exception, tagged; on a runner, fact's own bugs only."""

import dataclasses
import json
import logging
from typing import Any

import httpx
import pytest
import sentry_sdk
from fact.core.error_monitors import CONTROL_WORKER_MONITOR
from fact.core.error_reports import close_error_reports
from fact.core.held_secrets import hold
from fact.core.secrets import MARKER, scrub_held
from fact.core.settings import Settings
from fact.worker.error_monitor import check_in
from fact.worker.error_reports import ErrorReportInterceptor, RunnerReports, fact_bug
from sentry_stub import DSN, StubTransport, reporting
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment


@dataclasses.dataclass
class _Input:
    run_id: str


class _Next:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def execute_activity(self, _input: Any) -> Any:  # noqa: ANN401
        raise self.error


def _fact_bug() -> None:
    scrub_held(None, {"token": "value"})  # type: ignore[arg-type] - fails inside `fact.core.secrets`


def _project_code() -> None:
    msg = "the project's own code failed"
    raise KeyError(msg)


async def _run_activity(error: Exception) -> None:
    inbound = ErrorReportInterceptor("acme").intercept_activity(_Next(error))  # type: ignore[arg-type]
    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, workflow_type="standard", activity_type="run_script")
    input_ = type("ExecuteActivityInput", (), {"args": (_Input("run-7"),)})()
    with pytest.raises(type(error)):
        await env.run(inbound.execute_activity, input_)


def _raised(fn: Any) -> Exception:  # noqa: ANN401
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - whatever it raised
        return exc
    raise AssertionError


async def test_an_exception_escaping_an_activity_is_reported_with_its_run_project_workflow_and_activity() -> None:
    with reporting() as sent:
        await _run_activity(RuntimeError("bug"))
        await _run_activity(ApplicationError("refused on purpose", non_retryable=True))  # an expected failure

    (event,) = sent.events
    tags = event["tags"]
    assert (tags["run_id"], tags["project"], tags["workflow"], tags["activity"]) == (
        "run-7",
        "acme",
        "standard",
        "run_script",
    )


async def test_a_runner_reports_only_facts_own_bugs() -> None:
    with reporting(keep=fact_bug) as sent:
        await _run_activity(_raised(_project_code))  # innermost in-app frame: the project's
        await _run_activity(ApplicationError("checks failed"))  # a typed step outcome
        await _run_activity(_raised(_fact_bug))  # innermost in-app frame: `fact.core.secrets`

    (event,) = sent.events
    assert event["exception"]["values"][-1]["stacktrace"]["frames"][-1]["module"] == "fact.core.secrets"


async def test_the_control_worker_checks_in_only_once_temporal_answered() -> None:
    async def answers() -> bool:
        return True

    async def down() -> bool:
        raise ConnectionError

    with reporting() as sent:
        assert not await check_in(down)
        assert await check_in(answers)

    assert [(c["monitor_slug"], c["status"]) for c in sent.check_ins] == [(CONTROL_WORKER_MONITOR, "ok")]
    assert sent.check_ins[0]["monitor_config"]["checkin_margin"] == 15  # noqa: PLR2004


def _version_api(answers: list[httpx.Response]) -> httpx.AsyncClient:
    def answer(_request: httpx.Request) -> httpx.Response:
        return answers.pop(0)

    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def _telemetry(dsn: str | None) -> httpx.Response:
    return httpx.Response(200, json={"telemetry": {"sentry_dsn": dsn, "sentry_environment": "production"}})


async def test_a_runner_follows_the_dsn_each_version_read_answers() -> None:
    answers = [httpx.Response(503), _telemetry(DSN), _telemetry(DSN), _telemetry(None)]
    async with _version_api(answers) as http:
        reports = RunnerReports(Settings(), http, transport=StubTransport())
        try:
            assert [await reports.check() for _ in range(4)] == [False, True, True, False]
        finally:
            close_error_reports()
    assert not sentry_sdk.get_client().is_active()


async def test_a_runner_with_reports_turned_off_never_reads_the_dsn() -> None:
    settings = Settings()
    settings = settings.model_copy(update={"sentry": settings.sentry.model_copy(update={"report_errors": False})})
    async with _version_api([]) as http:  # any read would fail: no answer left
        assert not await RunnerReports(settings, http).check()


async def test_a_runner_event_is_scrubbed_of_what_it_was_given_while_it_runs() -> None:
    token = "ghs_" + "x" * 36  # a run's GitHub token, given after the runner started
    stub = StubTransport()
    async with _version_api([_telemetry(DSN)]) as http:
        reports = RunnerReports(Settings(), http, transport=stub)
        try:
            assert await reports.check()
            release = hold(lambda: {"GitHub token (read)": token})
            try:
                logging.getLogger("fact.worker.test").warning("pushing with %s", token)  # a breadcrumb
                await _run_activity(_raised(_fact_bug))
            finally:
                release()
            sentry_sdk.flush()
        finally:
            close_error_reports()

    (event,) = stub.events
    assert token not in json.dumps(event)
    assert MARKER in json.dumps(event["breadcrumbs"])
