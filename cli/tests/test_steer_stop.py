"""`fact steer` and `fact stop` against a mocked API; the real handlers are tested in api/tests."""

import json

import httpx
import pytest
from fact.cli import api_client
from fact.cli.main import app
from fact.core.settings import Settings
from typer.testing import CliRunner


def _api(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> list[tuple[str, str, object]]:
    """Fake a run `abc123`; return the POSTs received as (method, path, body)."""
    posts: list[tuple[str, str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST":
            posts.append((request.method, path, json.loads(request.content)))
            return httpx.Response(200, json={})
        if path == "/api/v1/runs":  # lookup by workflow id
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"id": "abc123"})

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(api_client, "make_client", lambda: httpx.Client(base_url=settings.api_url, transport=transport))
    return posts


def test_steer_sends_the_text(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    posts = _api(monkeypatch, settings)

    result = CliRunner().invoke(app, ["steer", "abc123", "use the fixture"])

    assert result.exit_code == 0, result.output
    assert posts == [("POST", "/api/v1/runs/abc123/instructions", {"text": "use the fixture"})]


def test_stop_sends_the_reason(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    posts = _api(monkeypatch, settings)

    result = CliRunner().invoke(app, ["stop", "abc123", "--reason", "newer workflow"])

    assert result.exit_code == 0, result.output
    assert posts == [("POST", "/api/v1/runs/abc123/stop", {"reason": "newer workflow", "force": False})]
    assert "handoff note" in result.output


def test_stop_force_prints_the_workspace_to_delete(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    posts = _api(monkeypatch, settings)

    result = CliRunner().invoke(app, ["stop", "abc123", "--force"])

    assert result.exit_code == 0, result.output
    assert posts == [("POST", "/api/v1/runs/abc123/stop", {"reason": "", "force": True})]
    assert str(settings.workspaces_dir / "abc123") in result.output


def test_stop_of_an_unknown_workflow_id_fails(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    posts = _api(monkeypatch, settings)

    result = CliRunner().invoke(app, ["stop", "run-nope-1"])

    assert result.exit_code == 1
    assert "run-nope-1" in result.output
    assert posts == []


@pytest.mark.parametrize("command", ["gate", "inbox"])
def test_gates_and_notifications_are_answered_in_the_ui_only(command: str) -> None:
    result = CliRunner().invoke(app, [command])

    assert result.exit_code != 0
    assert "No such command" in result.output
