"""
Fakes shared by the runner home tests: a stand-in API, the runner's user service, the home folder.

The API is a stand-in (`runner_home_pools.TRANSPORT`) that knows which pool each token serves and records the
revocations; starting a runner, in the foreground or as the user service, is recorded, never done.
"""

import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import yaml
from fact.cli import machine_size, runner_home_commands, runner_home_pools
from fact.cli.main import app
from fact.cli.runner_service import ServiceState
from fact.core.runner_home import DATA_DIR_VAR
from fact.core.settings import CONFIG_VAR, reset_settings
from typer.testing import CliRunner

API = "https://app.example"
TOKENS = {"tok-acme": "acme/docker", "tok-beta": "beta/box", "tok-factory": "_factory/docker"}  # each token's pool


def docker_info(*security: str, os: str = "Debian GNU/Linux 13 (trixie)", **fields: bool) -> str:
    """Return what `docker info` prints of a machine of 4 CPUs and 16 GB: a system daemon's, but for `security`."""
    limits = {"CpuCfsQuota": True, "MemoryLimit": True, "PidsLimit": True} | fields
    size = {"NCPU": 4, "MemTotal": 16 * machine_size.GIB}
    return json.dumps({"OperatingSystem": os, "SecurityOptions": ["name=cgroupns", *security], **size, **limits})


ROOTLESS = docker_info("name=rootless")


class StandInApi:
    def __init__(self) -> None:
        self.revoked: list[str] = []
        self.temporal: dict[str, str | None] | None = None  # the public frontend it gives runners
        self.version: dict[str, str] = {}  # its commit and fact version
        self.secrets: dict[str, list[str]] = {}  # the secret names each project needs
        self.stopped: list[str] = []  # the tokens of the runners that said they stopped

    def __call__(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - one answer per route
        if request.url.path == "/api/v1/version":  # public
            return httpx.Response(200, json={"temporal": self.temporal, **self.version})
        token = request.headers["Authorization"].removeprefix("Bearer ")
        if token not in TOKENS or token in self.revoked:
            return httpx.Response(401)
        if request.method == "GET" and request.url.path == "/api/v1/runner/projects":
            owner = TOKENS[token].split("/")[0]  # the factory project is listed for every pool token
            return httpx.Response(200, json=[{"name": n} for n in dict.fromkeys([owner, "_factory"])])
        if request.url.path.endswith("/secrets"):
            project = request.url.path.split("/")[-2]
            return httpx.Response(200, json={"secrets": self.secrets.get(project, [])})
        if request.method == "DELETE" and request.url.path == "/api/v1/runner/heartbeat":
            self.stopped += [token, *filter(None, request.headers.get("X-Fact-Pool-Tokens", "").split(","))]
            return httpx.Response(204)
        if request.method == "DELETE" and request.url.path == "/api/v1/runner/token":
            self.revoked.append(token)
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    folder = tmp_path / "home"
    monkeypatch.setenv(DATA_DIR_VAR, str(folder))
    monkeypatch.delenv(CONFIG_VAR, raising=False)
    monkeypatch.setattr(machine_size, "RUN", lambda _argv: ROOTLESS)  # never the Docker of the tests' own machine
    yield folder
    reset_settings()


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> StandInApi:
    stand_in = StandInApi()
    monkeypatch.setattr(runner_home_pools, "TRANSPORT", httpx.MockTransport(stand_in))
    return stand_in


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Record the runners `join` starts in the foreground, and start none."""
    calls: list[Path] = []
    monkeypatch.setattr(runner_home_commands, "start_runner", calls.append)
    return calls


class FakeService:
    """The runner's user service, its OS left alone: what was done to it, in order."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.is_installed = False
        self.is_running = False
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
        self.is_running = False

    def leave_workers_on_stop(self) -> None:
        pass

    def state(self) -> ServiceState:
        if self.is_running:
            return ServiceState.RUNNING
        return ServiceState.STOPPED if self.is_installed else ServiceState.NOT_INSTALLED


@pytest.fixture(autouse=True)
def service(monkeypatch: pytest.MonkeyPatch) -> FakeService:
    fake = FakeService()
    monkeypatch.setattr(runner_home_commands, "SERVICE", lambda _folder: fake)
    return fake


def _join(*args: str) -> str:
    result = CliRunner().invoke(app, ["runner", "join", "--api", API, *args])
    assert result.exit_code == 0, result.output
    return result.output


def _config(home: Path) -> dict:
    return yaml.safe_load((home / "fact.yaml").read_text(encoding="utf-8"))
