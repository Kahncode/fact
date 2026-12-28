"""
`fact runner --api <url> --pool <project>/<pool> --token <pool token> ...`: one token per pool.

The runner, and each pinned runner it starts, join with them, carried in the environment, never on a command line.
"""

import json
from pathlib import Path

import pytest
from fact.cli import runner_credential, runner_follow, runner_run
from fact.cli.main import app
from fact.core.generations import Generation
from fact.core.runner_auth import (
    MACHINE_HEADER,
    POOL_TOKENS_HEADER,
    RUNNER_POOLS_VAR,
    runner_headers,
    token_problem,
)
from fact.core.runner_home import DATA_DIR_VAR
from fact.core.runner_settings import RunnerPool, RunnerSettings
from fact.core.settings import CONFIG_VAR, Settings, get_settings, reset_settings
from typer.testing import CliRunner

TOKEN = "fact_pool_secret"  # noqa: S105 - fake
OTHER = "fact_pool_other"
API = "https://app.example"
ENV = "FACT_POOL_TOKEN_1"


def test_no_follow_runs_the_runner_with_the_api_its_pools_and_their_tokens(
    settings: Settings,  # noqa: ARG001 - this checkout's settings
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[tuple[list[str], dict[str, str]]] = []
    monkeypatch.delenv("FACT_SERVICE_TOKEN", raising=False)
    monkeypatch.setattr(runner_run, "run_until_drained", lambda argv, env: ran.append((argv, env)) or 0)
    args = ["runner", "--api", API, "--pool", "fact/docker", "--token", TOKEN, "--pool", "beta/docker"]
    result = CliRunner().invoke(app, [*args, "--token", OTHER, "--machine-id", "pc", "--no-follow"])
    assert result.exit_code == 0, result.output
    assert TOKEN not in result.output
    ((argv, env),) = ran
    assert argv[-2:] == ["--machine-id", "pc"]
    assert TOKEN not in " ".join(argv)
    assert env["FACT_API__URL"] == API
    assert json.loads(env[RUNNER_POOLS_VAR]) == [
        {"pool": "fact/docker", "token": TOKEN},
        {"pool": "beta/docker", "token": OTHER},
    ]


def test_the_settings_slots_go_to_the_version_run(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = RunnerPool(pool="fact/docker", token=TOKEN)
    configured = settings.model_copy(update={"runner": RunnerSettings(slots=4, pools=[entry])})
    monkeypatch.setattr(runner_run, "get_settings", lambda: configured)
    ran: list[list[str]] = []
    monkeypatch.setattr(runner_run, "run_until_drained", lambda argv, _env: ran.append(argv) or 0)
    CliRunner().invoke(app, ["runner", "--no-follow"])
    assert ran[0][-2:] == ["--slots", "4"]


def test_a_followed_versions_runner_gets_the_same_api_pools_and_tokens(settings: Settings, tmp_path: Path) -> None:
    joined = runner_credential.with_credential(settings, API, ["fact/docker", "beta/docker"], [TOKEN, OTHER])
    assert runner_headers(joined, "pc") == {
        "Authorization": f"Bearer {TOKEN}",
        POOL_TOKENS_HEADER: OTHER,
        MACHINE_HEADER: "pc",
    }
    generation = Generation("1-abc", "abc")
    child = runner_follow.pinned_worker(joined, ["--slots", "2"], tmp_path / "abc", generation)
    assert child.env["FACT_API__URL"] == API
    assert [p["token"] for p in json.loads(child.env[RUNNER_POOLS_VAR])] == [TOKEN, OTHER]
    assert child.argv[-2:] == ["--slots", "2"]


def test_an_entry_without_a_token_the_command_line_does_not_name_is_not_served(settings: Settings) -> None:
    entries = [RunnerPool(pool="beta/docker"), RunnerPool(pool="acme/docker", token=OTHER)]
    configured = settings.model_copy(update={"runner": RunnerSettings(pools=entries)})
    joined = runner_credential.with_credential(configured, API, ["fact/docker"], [TOKEN])
    assert [e.pool for e in joined.runner.pools] == ["acme/docker", "fact/docker"]
    assert token_problem(joined) == ""


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (["--token", TOKEN], "1 --token for 0 --pool"),
        (["--pool", "fact/docker", "--pool", "fact/gpu", "--token", TOKEN], "1 --token for 2 --pool"),
        (["--pool", "docker", "--token", TOKEN], "<project>/<pool>"),
    ],
)
def test_tokens_not_one_per_pool_or_a_pool_without_its_project_are_refused(
    settings: Settings,  # noqa: ARG001
    args: list[str],
    error: str,
) -> None:
    result = CliRunner().invoke(app, ["runner", "--api", API, *args, "--no-follow"])
    assert result.exit_code == 2  # noqa: PLR2004
    assert error in result.output


def test_a_runner_home_left_with_no_pool_still_runs_and_one_never_joined_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[Settings] = []
    monkeypatch.setattr(runner_run, "run_until_drained", lambda *_args: started.append(get_settings()) or 0)
    monkeypatch.setenv(CONFIG_VAR, str(tmp_path / "fact.yaml"))
    monkeypatch.setenv(DATA_DIR_VAR, str(tmp_path))
    reset_settings()
    assert CliRunner().invoke(app, ["runner", "--no-follow"]).exit_code == 2  # noqa: PLR2004

    (tmp_path / "fact.yaml").write_text(f"api: {{url: {API}}}\nrunner: {{pools: []}}\n", encoding="utf-8")
    reset_settings()

    assert CliRunner().invoke(app, ["runner", "--no-follow"]).exit_code == 0  # its worker waits for a pool
    assert [s.api_url for s in started] == [API]


def test_a_pool_named_without_its_token_keeps_the_variable_its_settings_name(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ENV, TOKEN)
    entries = [RunnerPool(pool="fact/docker", token_env=ENV), RunnerPool(pool="acme/docker", token=OTHER)]
    configured = settings.model_copy(update={"runner": RunnerSettings(pools=entries)})
    joined = runner_credential.with_credential(configured, API, ["fact/docker"], [])
    assert [(e.pool, e.token_env) for e in joined.runner.pools] == [("acme/docker", None), ("fact/docker", ENV)]
    assert runner_headers(joined, "pc")[POOL_TOKENS_HEADER] == TOKEN


def test_a_followed_versions_runner_runs_each_pool_as_its_entry_says_and_a_token_keeps_it(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ENV, OTHER)
    entries = [
        RunnerPool(pool="fact/docker", memory="2g", cpus=1, pids=64, run_args=["--network=none"]),
        RunnerPool(pool="acme/local", type="local", token_env=ENV),
    ]
    configured = settings.model_copy(update={"runner": RunnerSettings(pools=entries)})
    joined = runner_credential.with_credential(configured, API, ["fact/docker"], [TOKEN])  # a new token, the same entry
    child = runner_follow.pinned_worker(joined, [], tmp_path / "abc", Generation("1-abc", "abc"))
    passed = {p["pool"]: p for p in json.loads(child.env[RUNNER_POOLS_VAR])}
    assert passed["fact/docker"] == {
        "pool": "fact/docker",
        "memory": "2g",
        "cpus": 1.0,
        "pids": 64,
        "run_args": ["--network=none"],
        "token": TOKEN,
    }
    assert passed["acme/local"] == {"pool": "acme/local", "type": "local", "token": OTHER}
    read = RunnerSettings.model_validate({"pools": list(passed.values())}).pools  # as the followed version reads them
    assert [(e.pool, e.type, e.memory) for e in read] == [
        ("acme/local", "local", "8g"),
        ("fact/docker", "docker", "2g"),
    ]
