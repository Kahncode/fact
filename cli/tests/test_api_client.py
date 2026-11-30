"""The CLI's API calls against a mocked API, and the commands `fact` has."""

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


def test_fact_has_only_the_machine_commands() -> None:
    # The UI is the product: the CLI runs the factory and operates its machine, nothing a person does with tasks or runs.
    assert [command.name for command in app.registered_commands] == [
        "dev",
        "use",
        "runner",
        "control",
        "shutdown",
        "cleanup",
        "reset",
        "versions",
    ]
    assert [group.name for group in app.registered_groups] == ["scheduler"]
