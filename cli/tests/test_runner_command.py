"""`fact runner --api <url> --token <pool token>`: the runner, and each pinned runner it starts, join with that token."""

from pathlib import Path

import pytest
from fact.cli import runner
from fact.cli.main import app
from fact.core.generations import Generation
from fact.core.runner_auth import MACHINE_HEADER, runner_headers
from fact.core.settings import Settings
from typer.testing import CliRunner

TOKEN = "fact_pool_secret"  # noqa: S105 - fake
API = "https://app.example"


def test_no_follow_runs_the_runner_with_the_api_and_the_token(
    settings: Settings, monkeypatch: pytest.MonkeyPatch  # noqa: ARG001 - this checkout's settings
) -> None:
    ran: list[tuple[list[str], dict[str, str]]] = []
    monkeypatch.delenv("FACT_SERVICE_TOKEN", raising=False)
    monkeypatch.setattr(runner, "run_until_drained", lambda argv, env: ran.append((argv, env)) or 0)
    args = ["runner", "--api", API, "--token", TOKEN, "--pool", "docker", "--machine-id", "pc", "--no-follow"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert TOKEN not in result.output
    ((argv, env),) = ran
    assert argv[-4:] == ["--pool", "docker", "--machine-id", "pc"]
    assert (env["FACT_API__URL"], env["FACT_POOL_TOKEN"]) == (API, TOKEN)


def test_a_followed_versions_runner_gets_the_same_api_and_token(settings: Settings, tmp_path: Path) -> None:
    joined = runner.with_credential(settings, API, TOKEN)
    assert runner_headers(joined, "pc") == {"Authorization": f"Bearer {TOKEN}", MACHINE_HEADER: "pc"}
    generation = Generation("1-abc", "abc")
    (child,) = runner.pinned_worker(joined, "runner", ["--pool", "docker"], tmp_path / "abc", generation)
    assert (child.env["FACT_API__URL"], child.env["FACT_POOL_TOKEN"]) == (API, TOKEN)
    assert child.argv[-2:] == ["--pool", "docker"]
    (control,) = runner.pinned_worker(joined, "control", [], tmp_path / "abc", generation)
    assert "FACT_POOL_TOKEN" not in control.env  # the control worker keeps the factory's own credential


def test_a_pool_token_without_its_pool_is_refused(settings: Settings) -> None:  # noqa: ARG001
    result = CliRunner().invoke(app, ["runner", "--api", API, "--token", TOKEN, "--no-follow"])
    assert result.exit_code == 2  # noqa: PLR2004
    assert "--pool" in result.output
