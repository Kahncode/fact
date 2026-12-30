"""
`fact runner join` and `status`: the pools of this machine's runner, kept in its runner home.

The API is a stand-in (`runner_home_pools.TRANSPORT`, `runner_home_fakes`) that knows which pool each token serves
and records the revocations; starting a runner, in the foreground or as the user service, is recorded, never done.
"""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fact.cli import runner_join
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.main import app
from fact.cli.runner_home_status import status_lines
from fact.core.runner_auth import POOL_TOKENS_HEADER, RUNNER_POOLS_VAR, runner_env, runner_headers
from fact.core.runner_home import HEARTBEATS_SUBDIR, SERVICE_LOG
from fact.core.runner_home_files import Home
from fact.core.settings import CONFIG_VAR, get_settings, pool_token, reset_settings
from runner_home_fakes import (
    API,
    FakeService,
    StandInApi,
    _config,
    _join,
    api,  # noqa: F401 - fixture
    home,  # noqa: F401 - fixture
    service,  # noqa: F401 - fixture
    started,  # noqa: F401 - fixture
)
from typer.testing import CliRunner


@pytest.mark.usefixtures("api")
def test_join_writes_the_type_only_when_given_and_never_a_token_in_fact_yaml(
    home: Path, started: list[Path], service: FakeService
) -> None:
    output = _join("--pool", "acme/docker", "--token", "tok-acme", "--type", "local", "--slots", "2", "--no-service")
    _join("--pool", "beta/box", "--token", "tok-beta", "--no-service")

    entries = {e["pool"]: e for e in _config(home)["runner"]["pools"]}
    assert entries["acme/docker"] == {
        "pool": "acme/docker",
        "token_env": "FACT_POOL_TOKEN_1",
        "type": "local",
    }
    assert _config(home)["runner"]["slots"] == 2  # the machine's, kept by a join that names none  # noqa: PLR2004
    assert entries["beta/box"] == {"pool": "beta/box", "token_env": "FACT_POOL_TOKEN_2"}  # docker, the default
    config = (home / "fact.yaml").read_text(encoding="utf-8")
    assert "tok-acme" not in config
    assert "tok-beta" not in config
    assert "tok-acme" not in output
    env = (home / ".env").read_text(encoding="utf-8")
    assert "FACT_POOL_TOKEN_1=tok-acme" in env
    assert "FACT_POOL_TOKEN_2=tok-beta" in env
    assert started == [home, home]  # no runner ran: each join started one in the foreground, as --no-service asks
    assert service.calls == []


@pytest.mark.usefixtures("api")
def test_join_installs_the_service_when_missing_and_starts_it(
    home: Path, started: list[Path], service: FakeService
) -> None:
    output = _join("--pool", "acme/docker", "--token", "tok-acme")
    assert service.calls == ["install", "start"]
    assert "Installed the runner's user service" in output
    assert str(home / ".env") in output  # where its secrets go

    _join("--pool", "beta/box", "--token", "tok-beta")  # installed and stopped: started again, not installed again
    assert service.calls == ["install", "start", "start"]
    assert started == []
    status = CliRunner().invoke(app, ["runner", "status"])
    assert "Service: stopped" in status.output.splitlines()


def _beat(home: Path, pools: list[str]) -> None:
    """Write the heartbeat a runner of `home` sent the API for `pools`, as `capacity.Advertiser` records it."""
    beat = {"sent_at": datetime.now(UTC).isoformat(), "ok": True, "pools": [{"pool": p, "runs": []} for p in pools]}
    (home / HEARTBEATS_SUBDIR).mkdir(parents=True, exist_ok=True)
    (home / HEARTBEATS_SUBDIR / "source.json").write_text(json.dumps(beat), encoding="utf-8")


@pytest.mark.usefixtures("api")
def test_two_projects_joined_are_one_runner_each_pool_with_its_own_token(
    home: Path, started: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _beat(home, ["acme/docker", "beta/box"])  # the running runner connected each pool once it read the home
    lock = DevLock(home / LOCK_NAME)
    lock.acquire()  # a runner runs on the home: it takes each pool within a second
    try:
        output = _join("--pool", "acme/docker", "--token", "tok-acme", "--slots", "3", "--yes")
        _join("--pool", "beta/box", "--token", "tok-beta")
        configured = CliRunner().invoke(app, ["runner", "configure", "--slots", "3"])
    finally:
        lock.release()
    assert started == []
    assert "acme/docker: connected, docker" in output.splitlines()  # waited for it, then its status
    assert "Saved. The runner applies it now." in configured.output

    monkeypatch.setenv(CONFIG_VAR, str(home / "fact.yaml"))  # as the runner reads it (`runner_home.use_home`)
    reset_settings()
    settings = get_settings()
    assert settings.api_url == API
    assert settings.data_dir == home
    assert [(e.pool, pool_token(e).get_secret_value()) for e in settings.runner.pools] == [
        ("acme/docker", "tok-acme"),
        ("beta/box", "tok-beta"),
    ]
    assert settings.runner.slots == 3  # noqa: PLR2004 - the machine's
    headers = runner_headers(settings, "pc")
    assert (headers["Authorization"], headers[POOL_TOKENS_HEADER]) == ("Bearer tok-acme", "tok-beta")
    env = runner_env(settings)  # what each process it starts gets: the home to read again, not the pools
    assert RUNNER_POOLS_VAR not in env
    assert env[CONFIG_VAR] == str((home / "fact.yaml").resolve())


@pytest.mark.usefixtures("api")
def test_join_with_a_runner_running_that_does_not_connect_the_pool_names_the_service_log(
    home: Path, started: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_join, "JOIN_WAIT_S", 0.0)  # its 15 s passed with no heartbeat of the pool
    lock = DevLock(home / LOCK_NAME)
    lock.acquire()
    try:
        output = _join("--pool", "acme/docker", "--token", "tok-acme", "--yes")
    finally:
        lock.release()
    assert started == []
    assert "acme/docker: not connected, docker" in output.splitlines()
    assert f"Not connected yet. See {home / SERVICE_LOG}" in output


@pytest.mark.usefixtures("started")
def test_join_with_a_token_the_api_refuses_writes_nothing(home: Path, api: StandInApi) -> None:
    api.revoked.append("tok-acme")
    result = CliRunner().invoke(app, ["runner", "join", "--api", API, "--pool", "acme/docker", "--token", "tok-acme"])
    assert result.exit_code == 1
    assert "refuses this token" in result.output
    assert not (home / "fact.yaml").exists()
    other = CliRunner().invoke(app, ["runner", "join", "--api", API, "--pool", "beta/box", "--token", "tok-beta"])
    assert other.exit_code == 0, other.output  # the API knows the token, for its own pool only
    bad = CliRunner().invoke(app, ["runner", "join", "--api", API, "--pool", "acme/docker", "--token", "tok-beta"])
    assert bad.exit_code == 1
    assert "not a token of acme/docker" in bad.output


@pytest.mark.usefixtures("api", "started")
def test_status_shows_each_pool_connected_or_not_its_runs_and_how_its_harnesses_sign_in(home: Path) -> None:
    _join("--pool", "acme/docker", "--token", "tok-acme", "--slots", "2")
    _join("--pool", "beta/box", "--token", "tok-beta")
    sign_ins = {"claude-code": "subscription", "codex": "missing"}
    beat = {
        "sent_at": datetime.now(UTC).isoformat(),
        "ok": True,
        "machine_id": "pc",
        "pools": [
            {
                "script_secrets_missing": ["USAGE_TOKEN"],
                "pool": "acme/docker",
                "slots": 2,
                "runs": ["r-1"],
                "harness_sign_ins": sign_ins,
            }
        ],
    }
    (home / HEARTBEATS_SUBDIR).mkdir(parents=True)
    (home / HEARTBEATS_SUBDIR / "source.json").write_text(json.dumps(beat), encoding="utf-8")
    lock = DevLock(home / LOCK_NAME)
    lock.acquire()
    try:
        result = CliRunner().invoke(app, ["runner", "status"])
    finally:
        lock.release()

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert "Runner: running" in lines
    at = lines.index("acme/docker: connected, docker")
    assert "r-1" in lines[at + 1]  # a record with no answer of the API: the run's id, its state unknown
    assert "beta/box: not connected, docker" in lines
    assert "Claude Code: subscription" in lines
    missing = next(line for line in lines if line.startswith("Codex: missing"))
    assert "fact runner configure" in missing
    assert any("missing: USAGE_TOKEN" in line and str(home / ".env") in line for line in lines)
    assert "Slots: 2, shared by its pools" in lines
    assert "Error reports: on" in lines


@pytest.mark.usefixtures("api", "started")
def test_status_says_once_what_pools_share_and_under_a_pool_only_what_is_its_own(home: Path) -> None:
    names = ["acme/docker", "beta/box", "gamma/box"]
    for name in names:
        _join("--pool", name, "--token", f"tok-{name.split('/')[0]}")
    _beat(home, names)
    path = home / HEARTBEATS_SUBDIR / "source.json"
    beat = json.loads(path.read_text(encoding="utf-8"))
    for pool in beat["pools"]:
        own = pool["pool"] == "acme/docker"
        pool["harness_sign_ins"] = {"claude-code": "api key" if own else "subscription", "codex": "subscription"}
    path.write_text(json.dumps(beat), encoding="utf-8")
    lock = DevLock(home / LOCK_NAME)
    lock.acquire()
    try:
        lines = status_lines(Home(home))
    finally:
        lock.release()

    assert sum("Docker: " in line for line in lines) == 1
    assert lines[lines.index("Claude Code: subscription") :][:6] == [
        "Claude Code: subscription",
        "Codex: subscription",
        "acme/docker: connected, docker",
        "  Claude Code: api key",
        "beta/box: connected, docker",
        "gamma/box: connected, docker",
    ]


@pytest.mark.usefixtures("api", "started")
def test_status_says_when_the_api_refuses_the_runners_calls(home: Path) -> None:
    _join("--pool", "acme/docker", "--token", "tok-acme")
    pools = [{"pool": "acme/docker", "runs": []}]
    beat = {
        "sent_at": datetime.now(UTC).isoformat(),
        "ok": False,
        "refused": "401, invalid credentials",
        "pools": pools,
    }
    (home / HEARTBEATS_SUBDIR).mkdir(parents=True)
    (home / HEARTBEATS_SUBDIR / "source.json").write_text(json.dumps(beat), encoding="utf-8")
    lock = DevLock(home / LOCK_NAME)
    lock.acquire()
    try:
        (line,) = [line for line in status_lines(Home(home)) if line.startswith("acme/docker")]
    finally:
        lock.release()

    assert "not connected" in line
    assert "401, invalid credentials" in line


def test_status_says_error_reports_are_off_once_the_home_turns_them_off(tmp_path: Path) -> None:
    (tmp_path / "fact.yaml").write_text("sentry:\n  report_errors: false\n", encoding="utf-8")

    assert "Error reports: off (sentry.report_errors: false)" in status_lines(Home(tmp_path))
