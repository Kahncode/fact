"""The CLI's API calls against a mocked API, and the commands the UI replaced."""

import httpx
import pytest
from fact.cli import api_client
from fact.cli.main import app
from fact.core.settings import Settings
from typer.testing import CliRunner


def test_an_api_call_with_the_api_down_says_so(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        msg = "refused"
        raise httpx.ConnectError(msg, request=request)

    transport = httpx.MockTransport(refuse)
    monkeypatch.setattr(api_client, "make_client", lambda: httpx.Client(base_url=settings.api_url, transport=transport))
    result = CliRunner().invoke(app, ["scheduler", "status"])

    assert result.exit_code == 1
    assert "Is `fact dev` running?" in result.output


@pytest.mark.parametrize("command", ["run", "status", "steer", "stop", "gate", "inbox"])
def test_the_ui_replaced_the_run_commands(command: str) -> None:
    result = CliRunner().invoke(app, [command, "abc123"])

    assert result.exit_code != 0
    assert "No such command" in result.output
