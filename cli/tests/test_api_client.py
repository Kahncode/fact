"""The CLI's API calls against a mocked API, and `fact` keeping only `dev` and `use`."""

import httpx
import pytest
from fact.cli import api_client, ops
from fact.cli.main import app
from fact.core.settings import Settings
from typer.testing import CliRunner


def test_an_api_call_with_the_api_down_says_so(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        msg = "refused"
        raise httpx.ConnectError(msg, request=request)

    transport = httpx.MockTransport(refuse)
    monkeypatch.setattr(api_client, "make_client", lambda: httpx.Client(base_url=settings.api_url, transport=transport))
    result = CliRunner().invoke(ops.app, ["scheduler", "status"])

    assert result.exit_code == 1
    assert "Is `fact dev` running?" in result.output


def test_fact_has_only_dev_and_use() -> None:
    assert [command.name for command in app.registered_commands] == ["dev", "use"]
    assert app.registered_groups == []
