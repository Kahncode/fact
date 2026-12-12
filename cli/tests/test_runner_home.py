"""
`fact runner join`, `leave` and `status`: the pools of this machine's runner, kept in its runner home.

The API is a stand-in (`runner_home.TRANSPORT`) that knows which pool each token serves and records the revocations;
starting a runner, in the foreground or as the user service, is recorded, never done.
"""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import yaml
from fact.cli import runner_home
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.main import app
from fact.cli.runner_service import ServiceState
from fact.core.runner_auth import POOL_TOKENS_HEADER, RUNNER_POOLS_VAR, runner_env, runner_headers
from fact.core.runner_home import DATA_DIR_VAR, HEARTBEATS_SUBDIR
from fact.core.settings import CONFIG_VAR, get_settings, reset_settings
from typer.testing import CliRunner

API = "https://app.example"
TOKENS = {"tok-acme": "acme/docker", "tok-beta": "beta/box", "tok-factory": "_factory/docker"}  # each token's pool


class StandInApi:
    def __init__(self) -> None:
        self.revoked: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        token = request.headers["Authorization"].removeprefix("Bearer ")
        if token not in TOKENS or token in self.revoked:
            return httpx.Response(401)
        if request.method == "GET" and request.url.path == "/api/v1/runner/projects":
            owner = TOKENS[token].split("/")[0]  # the factory project is listed for every pool token
            return httpx.Response(200, json=[{"name": n} for n in dict.fromkeys([owner, "_factory"])])
        if request.method == "DELETE" and request.url.path == "/api/v1/runner/token":
            self.revoked.append(token)
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    folder = tmp_path / "home"
    monkeypatch.setenv(DATA_DIR_VAR, str(folder))
    monkeypatch.delenv(CONFIG_VAR, raising=False)
    yield folder
    reset_settings()


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> StandInApi:
    stand_in = StandInApi()
    monkeypatch.setattr(runner_home, "TRANSPORT", httpx.MockTransport(stand_in))
    return stand_in


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Record the runners `join` starts in the foreground, and start none."""
    calls: list[Path] = []
    monkeypatch.setattr(runner_home, "start_runner", calls.append)
    return calls


class FakeService:
    """The runner's user service, its OS left alone: what was done to it, in order."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.is_installed = False
        self.definition = Path("fact-runner.service")

    def installed(self) -> bool:
        return self.is_installed

    def install(self) -> None:
        self.calls.append("install")
        self.is_installed = True

    def uninstall(self) -> None:
        self.calls.append("uninstall")
        self.is_installed = False

    def start(self) -> None:
        self.calls.append("start")

    def stop(self) -> None:
        self.calls.append("stop")

    def state(self) -> ServiceState:
        return ServiceState.STOPPED if self.is_installed else ServiceState.NOT_INSTALLED


@pytest.fixture(autouse=True)
def service(monkeypatch: pytest.MonkeyPatch) -> FakeService:
    fake = FakeService()
    monkeypatch.setattr(runner_home, "SERVICE", lambda _folder: fake)
    return fake


def _join(*args: str) -> str:
    result = CliRunner().invoke(app, ["runner", "join", "--api", API, *args])
    assert result.exit_code == 0, result.output
    return result.output


def _config(home: Path) -> dict:
    return yaml.safe_load((home / "fact.yaml").read_text(encoding="utf-8"))


@pytest.mark.usefixtures("api")
def test_join_writes_the_type_only_when_given_and_never_a_token_in_fact_yaml(
    home: Path, started: list[Path], service: FakeService
) -> None:
    output = _join("--pool", "acme/docker", "--token", "tok-acme", "--type", "local", "--slots", "2", "--no-service")
    _join("--pool", "beta/box", "--token", "tok-beta", "--no-service")

    entries = {e["pool"]: e for e in _config(home)["runner"]["pools"]}
    assert entries["acme/docker"] == {
        "pool": "acme/docker",
        "slots": 2,
        "token_env": "FACT_POOL_TOKEN_1",
        "type": "local",
    }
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


@pytest.mark.usefixtures("api", "home")
def test_join_installs_the_service_when_missing_and_starts_it(started: list[Path], service: FakeService) -> None:
    output = _join("--pool", "acme/docker", "--token", "tok-acme")
    assert service.calls == ["install", "start"]
    assert "Installed the runner's user service" in output

    _join("--pool", "beta/box", "--token", "tok-beta")  # installed and stopped: started again, not installed again
    assert service.calls == ["install", "start", "start"]
    assert started == []
    status = CliRunner().invoke(app, ["runner", "status"])
    assert "Service: stopped" in status.output.splitlines()


@pytest.mark.usefixtures("api")
def test_two_projects_joined_are_one_runner_each_pool_with_its_own_token_and_slots(
    home: Path, started: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = DevLock(home / LOCK_NAME)
    lock.acquire()  # a runner runs on the home: it takes each pool at its next read
    try:
        output = _join("--pool", "acme/docker", "--token", "tok-acme", "--slots", "3")
        _join("--pool", "beta/box", "--token", "tok-beta")
    finally:
        lock.release()
    assert started == []
    assert "within a minute" in output

    monkeypatch.setenv(CONFIG_VAR, str(home / "fact.yaml"))  # as the runner reads it (`runner_home.use_home`)
    reset_settings()
    settings = get_settings()
    assert settings.api_url == API
    assert settings.data_dir == home
    assert [(e.pool, e.slots, e.pool_token().get_secret_value()) for e in settings.runner.pools] == [
        ("acme/docker", 3, "tok-acme"),
        ("beta/box", None, "tok-beta"),
    ]
    headers = runner_headers(settings, "pc")
    assert (headers["Authorization"], headers[POOL_TOKENS_HEADER]) == ("Bearer tok-acme", "tok-beta")
    env = runner_env(settings)  # what each process it starts gets: the home to read again, not the pools
    assert RUNNER_POOLS_VAR not in env
    assert env[CONFIG_VAR] == str((home / "fact.yaml").resolve())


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


@pytest.mark.usefixtures("started")
def test_join_a_factory_pool_takes_only_a_token_of_a_factory_pool(home: Path, api: StandInApi) -> None:  # noqa: ARG001
    args = ["runner", "join", "--api", API, "--pool", "_factory/docker", "--token"]
    bad = CliRunner().invoke(app, [*args, "tok-acme"])  # its projects list the factory's too
    assert bad.exit_code == 1
    assert "not a token of _factory/docker" in bad.output
    good = CliRunner().invoke(app, [*args, "tok-factory"])
    assert good.exit_code == 0, good.output


@pytest.mark.usefixtures("started")
def test_leave_revokes_the_pools_token_through_the_api_and_removes_it(home: Path, api: StandInApi) -> None:
    _join("--pool", "acme/docker", "--token", "tok-acme")
    _join("--pool", "beta/box", "--token", "tok-beta")

    result = CliRunner().invoke(app, ["runner", "leave", "acme/docker"])

    assert result.exit_code == 0, result.output
    assert api.revoked == ["tok-acme"]
    assert [e["pool"] for e in _config(home)["runner"]["pools"]] == ["beta/box"]
    env = (home / ".env").read_text(encoding="utf-8")
    assert "tok-acme" not in env
    assert "FACT_POOL_TOKEN_2=tok-beta" in env
    again = CliRunner().invoke(app, ["runner", "leave", "acme/docker"])
    assert again.exit_code == 1


@pytest.mark.usefixtures("api", "started")
def test_status_shows_each_pool_connected_or_not_its_runs_and_where_to_add_a_missing_secret(home: Path) -> None:
    _join("--pool", "acme/docker", "--token", "tok-acme", "--slots", "2")
    _join("--pool", "beta/box", "--token", "tok-beta")
    beat = {
        "sent_at": datetime.now(UTC).isoformat(),
        "ok": True,
        "machine_id": "pc",
        "pools": [{"pool": "acme/docker", "slots": 2, "runs": ["r-1"], "missing_secrets": ["CODEX_API_KEY"]}],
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
    assert "acme/docker: connected, docker, 2 slot(s), 1 run(s): r-1" in lines
    assert "beta/box: not connected, docker, 1 slot(s), 0 run(s)" in lines
    missing = next(line for line in lines if "CODEX_API_KEY" in line)
    assert str(home / "pools" / "acme.docker.env") in missing


@pytest.mark.usefixtures("started")
def test_leave_refuses_while_the_pool_has_runs_unless_forced(
    home: Path, api: StandInApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    _join("--pool", "acme/docker", "--token", "tok-acme")
    beat = {
        "sent_at": datetime.now(UTC).isoformat(),
        "ok": True,
        "machine_id": "pc",
        "pools": [{"pool": "acme/docker", "slots": 1, "runs": ["r-1"]}],
    }
    (home / HEARTBEATS_SUBDIR).mkdir(parents=True)
    (home / HEARTBEATS_SUBDIR / "source.json").write_text(json.dumps(beat), encoding="utf-8")
    monkeypatch.setattr(runner_home, "wait_dropped", lambda *_a, **_k: None)  # the runner would drop it at its read
    lock = DevLock(home / LOCK_NAME)
    lock.acquire()
    try:
        refused = CliRunner().invoke(app, ["runner", "leave", "acme/docker"])
        assert refused.exit_code == 1
        assert "r-1" in refused.output
        assert "--force" in refused.output
        assert api.revoked == []
        assert [e["pool"] for e in _config(home)["runner"]["pools"]] == ["acme/docker"]

        forced = CliRunner().invoke(app, ["runner", "leave", "acme/docker", "--force"])
    finally:
        lock.release()
    assert forced.exit_code == 0, forced.output
    assert "ends its 1 run(s) going on (r-1)" in forced.output
    assert api.revoked == ["tok-acme"]


@pytest.mark.usefixtures("started")
def test_uninstall_removes_the_service_revokes_every_token_and_deletes_the_home_once_confirmed(
    home: Path, api: StandInApi, service: FakeService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(TOKENS, "tok-orphan", "acme/docker")
    _join("--pool", "acme/docker", "--token", "tok-acme")
    _join("--pool", "beta/box", "--token", "tok-beta")
    with (home / ".env").open("a", encoding="utf-8") as env:  # a token a failed `leave` kept, its entry gone
        env.write("FACT_POOL_TOKEN_9=tok-orphan\n")

    declined = CliRunner().invoke(app, ["runner", "uninstall"], input="n\n")

    assert declined.exit_code == 0, declined.output
    assert service.calls[-1] == "uninstall"
    assert sorted(api.revoked) == ["tok-acme", "tok-beta", "tok-orphan"]
    assert home.is_dir()  # kept: the person said no
    assert _config(home)["runner"]["pools"] == []  # nothing revoked is left in it
    assert "Last step" in declined.output
    assert "uv tool uninstall fact-cli" in declined.output

    confirmed = CliRunner().invoke(app, ["runner", "uninstall"], input="y\n")
    assert confirmed.exit_code == 0, confirmed.output
    assert not home.exists()
