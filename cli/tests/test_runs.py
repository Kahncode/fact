"""`fact run` against a mocked API; showing, steering and stopping a run are on the run page in the UI."""

import json
from collections.abc import Callable

import httpx
import pytest
from fact.cli import api_client
from fact.cli.main import app
from fact.core.settings import Settings
from typer.testing import CliRunner

Handler = Callable[[httpx.Request], httpx.Response]


def _use(monkeypatch: pytest.MonkeyPatch, settings: Settings, handler: Handler) -> None:
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(api_client, "make_client", lambda: httpx.Client(base_url=settings.api_url, transport=transport))


def test_run_starts(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    bodies: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        started = {
            "run_id": "abc123",
            "workflow_id": "run-task-M1-02-1",
            "workflow_type": "standard",
            "project": "fact",
            "temporal_url": "http://localhost:8233/namespaces/default/workflows/run-task-M1-02-1",
        }
        return httpx.Response(201, json=started)

    _use(monkeypatch, settings, handler)
    result = CliRunner().invoke(app, ["run", "task:M1-02", "--force-deps"])

    assert result.exit_code == 0, result.output
    assert bodies == [{"task_key": "task:M1-02", "project": None, "override_deps": True}]
    assert "Started run-task-M1-02-1" in result.output
    assert "http://localhost:8233/namespaces/default/workflows/run-task-M1-02-1" in result.output


def test_run_refused_for_dependencies(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    detail = {"message": "x", "missing_deps": ["task:M1-01"]}
    _use(monkeypatch, settings, lambda _: httpx.Response(409, json={"detail": detail}))
    result = CliRunner().invoke(app, ["run", "task:M1-02"])
    assert result.exit_code == 1
    assert "unfinished dependencies: task:M1-01" in result.output
    assert "--force-deps" in result.output


def test_run_api_down(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        msg = "refused"
        raise httpx.ConnectError(msg, request=request)

    _use(monkeypatch, settings, handler)
    result = CliRunner().invoke(app, ["run", "task:M1-02"])
    assert result.exit_code == 1
    assert "Is `fact dev` running?" in result.output


@pytest.mark.parametrize("command", ["status", "steer", "stop"])
def test_the_run_page_replaced_the_run_commands(command: str) -> None:
    result = CliRunner().invoke(app, [command, "abc123"])
    assert result.exit_code != 0
    assert "No such command" in result.output


@pytest.mark.parametrize("command", ["gate", "inbox"])
def test_gates_and_notifications_are_answered_in_the_ui_only(command: str) -> None:
    result = CliRunner().invoke(app, [command])

    assert result.exit_code != 0
    assert "No such command" in result.output
