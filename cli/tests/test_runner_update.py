"""`fact runner update`: the installed `fact` brought to the factory's version, the launcher alone stopped meanwhile."""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_home_fakes by name

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fact.cli import runner_update, runner_version
from fact.cli.main import app
from fact.cli.use import PinError
from runner_home_fakes import (
    API,
    FakeService,
    StandInApi,
    home,  # noqa: F401 - fixture
    service,  # noqa: F401 - fixture
)
from typer.testing import CliRunner

pytestmark = pytest.mark.usefixtures("installed")

OLD, NEW = "a" * 40, "b" * 40


@pytest.fixture
def installed(home: Path, service: FakeService, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make this `fact` one installed at `OLD`, its factory at `NEW`, its service running on a home it cannot read."""
    stand_in = StandInApi()
    stand_in.version = {"factory_sha": NEW, "fact_version": "9.9.9"}
    monkeypatch.setattr(runner_version, "TRANSPORT", httpx.MockTransport(stand_in))
    _commit(monkeypatch, OLD)
    monkeypatch.setattr(runner_update, "_uv", lambda: "uv")
    service.is_installed = service.is_running = True
    home.mkdir(parents=True)
    config = {"api": {"url": API}, "runner": {"key_of_a_newer_fact": 1, "pools": [{"pool": "acme/docker"}]}}
    (home / "fact.yaml").write_text(json.dumps(config), encoding="utf-8")
    return home


def _commit(monkeypatch: pytest.MonkeyPatch, sha: str | None) -> None:
    monkeypatch.setattr(runner_version, "own_commit", lambda: sha)
    monkeypatch.setattr(runner_update, "own_commit", lambda: sha)


def _ran(monkeypatch: pytest.MonkeyPatch, code: int = 0) -> list[list[str]]:
    """Record the programs `update` starts in the user's home, waited for or not, and start none."""
    ran: list[list[str]] = []

    def run(argv: list[str], *, cwd: Path, **_: object) -> SimpleNamespace:
        assert cwd == Path.home()
        ran.append(argv)
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr(runner_update, "subprocess", SimpleNamespace(run=run, Popen=run))
    return ran


def _installs(monkeypatch: pytest.MonkeyPatch, version: Path, service: FakeService) -> None:
    """Have the factory's version installed in `version`, a fact that can finish the update, among `service.calls`."""
    marker = version / ".venv" / "Lib" / "site-packages" / runner_update.MARKER
    marker.parent.mkdir(parents=True)
    marker.touch()

    def install(*_args: object) -> Path:
        service.calls.append("version installed")
        return version

    monkeypatch.setattr(runner_update.version_venvs, "install", install)


def test_update_installs_first_then_stops_the_launcher_and_hands_over_to_the_factorys_version(
    service: FakeService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = tmp_path / "version"
    _installs(monkeypatch, version, service)
    ran = _ran(monkeypatch)

    result = CliRunner().invoke(app, ["runner", "update"])

    assert result.exit_code == 0, result.output
    assert service.calls == ["version installed", "stop"]  # the supervisor is away for the swap alone
    ((python, *args),) = ran
    assert Path(python).is_relative_to(version)  # never this fact's own files, which are being replaced
    assert args[:5] == ["-m", "fact.cli.main", "runner", "update", "--finish"]
    assert args[-1] == "--start"


def test_a_version_that_does_not_install_leaves_the_service_running(
    service: FakeService, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails(*_args: object) -> Path:
        msg = "uv pip install failed"
        raise PinError(msg)

    monkeypatch.setattr(runner_update.version_venvs, "install", fails)

    result = CliRunner().invoke(app, ["runner", "update"])

    assert result.exit_code == 1
    assert "uv pip install failed" in result.output
    assert service.calls == []  # nothing was stopped


def test_a_swap_that_fails_starts_the_service_again(
    service: FakeService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner_update.sys, "platform", "linux")  # the swap waited for, as on Linux and macOS
    _installs(monkeypatch, tmp_path / "version", service)
    _ran(monkeypatch, code=1)

    result = CliRunner().invoke(app, ["runner", "update"])

    assert result.exit_code == 1
    assert "did not finish" in result.output
    assert service.calls == ["version installed", "stop", "start"]


@pytest.mark.parametrize(("code", "said"), [(0, "Updated"), (2, "is not updated")])
def test_finishing_installs_that_versions_own_commit_and_always_starts_the_service(
    service: FakeService, monkeypatch: pytest.MonkeyPatch, code: int, said: str
) -> None:
    _commit(monkeypatch, NEW)
    ran = _ran(monkeypatch, code)

    result = CliRunner().invoke(app, ["runner", "update", "--finish", "", "--start"])

    assert said in result.output
    assert (result.exit_code == 0) is (code == 0)
    ((*_, requirement),) = ran
    assert requirement == f"fact-cli @ git+https://github.com/Kahncode/fact.git@{NEW}#subdirectory=cli"
    assert service.calls == ["start"]


def test_status_says_when_this_fact_is_not_the_factorys_version(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "run `fact runner update`" in CliRunner().invoke(app, ["runner", "status"]).output

    _commit(monkeypatch, NEW)
    assert "fact runner update" not in CliRunner().invoke(app, ["runner", "status"]).output


def test_a_fact_run_from_a_checkout_refuses_to_update(service: FakeService, monkeypatch: pytest.MonkeyPatch) -> None:
    _commit(monkeypatch, None)

    result = CliRunner().invoke(app, ["runner", "update"])

    assert result.exit_code == 1
    assert "update it with git" in result.output
    assert service.calls == []
