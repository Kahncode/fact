import contextlib
import os
import subprocess
from pathlib import Path

import pytest
import typer
from fact.cli import dev, dev_commands, dev_setup, relaunch
from fact.cli.dev_lock import DevLock
from fact.cli.main import app
from fact.core import generations
from fact.core.generations import Generation
from fact.core.settings import Settings
from typer.testing import CliRunner


@pytest.fixture(autouse=True)
def ui_sources(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Stand in for the UI's Vite dev server (no pnpm here); the repositories `fact dev` would have run it from."""
    started: list[Path] = []

    def fake(_settings: Settings, source: Path) -> contextlib.AbstractContextManager[None]:
        started.append(source)
        return contextlib.nullcontext()

    monkeypatch.setattr(dev, "ui_dev_server", fake)
    return started


def test_build_commands(settings: Settings, tmp_path: Path) -> None:
    temporal, api, foreman, runner = dev_commands.build_commands(settings, "/bin/temporal", environ={})

    assert temporal.argv[0] == "/bin/temporal"
    assert Path(temporal.argv[temporal.argv.index("--db-filename") + 1]) == tmp_path / "data" / "temporal.db"
    assert temporal.argv[temporal.argv.index("--port") + 1] == "7300"  # from settings.temporal.address
    assert api.argv[-2:] == ["-m", "fact.api"]
    assert (foreman.name, foreman.argv[-6:]) == (  # the service: each project due every dev_interval_seconds
        "foreman",
        ["-m", "fact.api.foreman", "--interval-seconds", "600.0", "--max-seconds", "60.0"],
    )
    assert foreman.wait_for == (
        settings.api.host,
        settings.api.port,
    )  # once the API (which migrates the database) is up
    assert (runner.name, runner.argv[-4:]) == ("worker-runner", ["-m", "fact.worker", "--role", "runner"])
    assert runner.wait_for == ("localhost", 7300)  # it starts once Temporal listens


@pytest.mark.usefixtures("settings")
def test_dev_fails_without_temporal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dev_setup, "tools_dir", lambda: tmp_path / "no-tools")
    monkeypatch.setattr(dev.shutil, "which", lambda _: None)
    called = []
    monkeypatch.setattr(dev, "run_all", called.append)

    result = CliRunner().invoke(app, ["dev"])

    assert result.exit_code == 1
    assert "`temporal` is not on PATH" in result.output
    assert called == []


@pytest.mark.parametrize(("supervisor_code", "exit_code"), [(130, 0), (3, 3)])  # 130: Ctrl-C is a clean stop
def test_dev_creates_data_dir_and_exits_with_the_supervisor_code(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    ui_sources: list[Path],
    supervisor_code: int,
    exit_code: int,
) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda _: "temporal")
    monkeypatch.setattr(dev, "run_all", lambda _specs, _run_dir, _restarter: supervisor_code)

    result = CliRunner().invoke(app, ["dev"])

    assert result.exit_code == exit_code
    assert settings.data_dir.is_dir()
    assert ui_sources == [dev.REPO_ROOT]  # from the source tree, `fact dev` itself runs the UI dev server


def test_a_second_dev_exits_naming_the_running_one(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dev.shutil, "which", lambda _: "temporal")
    called = []
    monkeypatch.setattr(dev, "run_all", lambda *args: called.append(args) or 0)
    running = DevLock(settings.data_dir / "fact-dev.lock")
    running.acquire()
    try:
        result = CliRunner().invoke(app, ["dev"])
    finally:
        running.release()

    assert result.exit_code == 1
    assert f"fact dev is already running (pid {os.getpid()}" in result.output
    assert called == []


@pytest.mark.parametrize(
    ("address", "endpoint"),
    [("localhost:7233", ("localhost", 7233)), ("[::1]:7300", ("::1", 7300)), (":7233", ("localhost", 7233))],
)
def test_temporal_endpoint(address: str, endpoint: tuple[str, int]) -> None:
    assert dev_commands.temporal_endpoint(Settings(temporal={"address": address})) == endpoint


def test_temporal_endpoint_rejects_missing_port() -> None:
    with pytest.raises(typer.BadParameter, match="host:port"):
        dev_commands.temporal_endpoint(Settings(temporal={"address": "localhost"}))


def test_build_commands_from_pinned(settings: Settings, tmp_path: Path) -> None:
    checkout = tmp_path / "pinned" / "abc"
    generation = Generation(id="2-abcabcabcabc", factory="abc")
    runner = dev_commands.worker_command(settings, checkout, generation, environ={})
    temporal, api, foreman, *_ = dev_commands.build_commands(
        settings, "temporal", checkout, environ={}, workers=[runner]
    )

    python = str(dev.venv_python(checkout))
    assert api.argv == [python, "-m", "fact.api"]
    assert (foreman.argv[:3], foreman.build) == ([python, "-m", "fact.api.foreman"], "abc")
    assert runner.name == "worker-2-abcabcabcabc-runner"
    assert runner.argv == [python, "-m", "fact.worker", "--role", "runner", "--generation", "2-abcabcabcabc"]
    assert (runner.env, runner.build) == ({}, "abc")  # the checkout reads its own fact.yaml and .env
    # the runner hosts project code: it starts without the factory's secrets, which the API keeps
    assert {"FACT_SERVICE_TOKEN", "FACT_GITHUB_APP_PRIVATE_KEY"} <= set(runner.unset) - set(api.unset)
    assert (api.env, api.build) == ({}, "abc")
    assert temporal.env == {}


def test_dev_pinned_without_pin_fails(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ARG001
    monkeypatch.setattr(dev.shutil, "which", lambda name: name)
    called = []
    monkeypatch.setattr(dev, "run_all", called.append)

    result = CliRunner().invoke(app, ["dev", "--pinned"])

    assert result.exit_code == 1
    assert "fact use" in result.output
    assert called == []


def _pinned(settings: Settings, sha: str) -> Path:
    checkout = settings.pinned_dir / "factory" / sha
    checkout.mkdir(parents=True)
    (checkout / "pyproject.toml").write_text("", encoding="utf-8")
    dev.venv_python(checkout).parent.mkdir(parents=True)
    dev.venv_python(checkout).write_text("", encoding="utf-8")
    (settings.pinned_dir / "current").write_text(f"{sha}\n", encoding="utf-8")
    return checkout


def test_dev_pinned_runs_current_pin(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, ui_sources: list[Path]
) -> None:
    sha = "c" * 40
    checkout = _pinned(settings, sha)
    monkeypatch.setattr(dev.shutil, "which", lambda name: name)
    started: list[list[str]] = []

    def fake_run_all(specs: list, _run_dir: object, _restarter: object, _on_exit: object) -> int:
        started.extend(s.argv for s in specs)
        return 130

    monkeypatch.setattr(dev, "run_all", fake_run_all)

    result = CliRunner().invoke(app, ["dev", "--pinned", "--in-pin", "--source", "elsewhere"])

    assert result.exit_code == 0, result.output
    assert f"Running pinned {sha}" in result.output
    assert started[1][0] == str(dev.venv_python(checkout))
    generation = generations.newest(generations.generations_dir(settings.data_dir))
    assert generation is not None
    assert generation.factory == sha  # the pin's first start records its generation
    assert started[2][:3] == [str(dev.venv_python(checkout)), "-m", "fact.api.foreman"]  # the pin's foreman
    assert started[3][-4:] == ["--role", "runner", "--generation", generation.id]
    assert len(started) == 4  # noqa: PLR2004 - Temporal, the API, the foreman, the runner (not the UI dev server)
    assert ui_sources == []  # its launcher runs the UI dev server


@pytest.mark.parametrize(
    ("args", "passed"),
    [
        (["--pinned"], ["--pinned"]),
        (["--follow", "main"], ["--follow", "main", "--on", "commit"]),
        (["--follow", "main", "--on", "version"], ["--follow", "main", "--on", "version"]),
    ],
)
def test_the_launcher_runs_fact_dev_from_each_new_pin_until_it_ends(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, ui_sources: list[Path], args: list[str], passed: list[str]
) -> None:
    first = _pinned(settings, "c" * 40)
    monkeypatch.setattr(dev.shutil, "which", lambda name: name)
    ran: list[list[str]] = []
    pins = [first]

    def fake_run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        ran.append(argv)
        if len(ran) == 1:
            pins.append(_pinned(settings, "f" * 40))  # the follower pinned another, whose CLI changed
            return subprocess.CompletedProcess(argv, relaunch.RESTART)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(relaunch.subprocess, "run", fake_run)

    result = CliRunner().invoke(app, ["dev", *args])

    assert result.exit_code == 0, result.output
    assert [argv[0] for argv in ran] == [str(dev.venv_python(pin)) for pin in pins]
    assert all(argv[3 : argv.index("--in-pin")] == ["dev", *passed] for argv in ran)
    assert ui_sources == [dev.REPO_ROOT]  # the launcher runs it, from its own repository


def test_children_start_without_the_venv_activation(settings: Settings, tmp_path: Path) -> None:
    venv = tmp_path / "factory" / ".venv"
    scripts = venv / ("Scripts" if dev_commands.IS_WINDOWS else "bin")
    other = tmp_path / "tools"
    environ = {"VIRTUAL_ENV": str(venv), "PATH": os.pathsep.join([str(scripts), str(other)])}

    temporal, api, foreman, runner = dev_commands.build_commands(settings, "temporal", environ=environ)

    assert api.env["PATH"] == foreman.env["PATH"] == runner.env["PATH"] == str(other)
    assert api.unset == foreman.unset == dev_commands.VENV_VARS
    assert set(dev_commands.VENV_VARS) <= set(runner.unset)
    assert temporal.unset == ()


def test_path_is_kept_without_an_active_venv() -> None:
    assert dev_commands.deactivated_path({"PATH": "/bin"}) is None


def test_dev_pinned_without_venv_fails(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    sha = "d" * 40
    (settings.pinned_dir / "factory" / sha).mkdir(parents=True)
    (settings.pinned_dir / "factory" / sha / "pyproject.toml").write_text("", encoding="utf-8")
    (settings.pinned_dir / "current").write_text(f"{sha}\n", encoding="utf-8")
    monkeypatch.setattr(dev.shutil, "which", lambda name: name)
    monkeypatch.setattr(dev, "run_all", lambda *_: 0)

    result = CliRunner().invoke(app, ["dev", "--pinned"])

    assert result.exit_code == 1
    assert "run `fact use` again" in result.output


def test_dev_follow_pins_when_nothing_is_pinned_and_supervises_with_a_follower(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    sha = "e" * 40
    checkout = settings.pinned_dir / "factory" / sha

    def fake_pin(_settings: Settings, ref: str, _uv: str) -> Path:
        assert ref == "main"
        dev.venv_python(checkout).parent.mkdir(parents=True)
        dev.venv_python(checkout).write_text("", encoding="utf-8")
        (checkout / "pyproject.toml").write_text("", encoding="utf-8")
        (settings.pinned_dir / "current").write_text(f"{sha}\n", encoding="utf-8")
        return checkout

    monkeypatch.setattr(dev.shutil, "which", lambda name: name)
    monkeypatch.setattr(dev, "pin", fake_pin)
    supervised = []
    monkeypatch.setattr(
        dev, "run_all", lambda _specs, _run_dir, restarter, _on_exit: supervised.append(restarter) or 130
    )

    result = CliRunner().invoke(app, ["dev", "--follow", "main", "--in-pin"])

    assert result.exit_code == 0, result.output
    assert supervised[0] is not None


def test_dev_on_without_follow_fails(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ARG001
    monkeypatch.setattr(dev.shutil, "which", lambda name: name)
    called = []
    monkeypatch.setattr(dev, "run_all", called.append)

    result = CliRunner().invoke(app, ["dev", "--on", "version"])

    assert result.exit_code == 1
    assert "--on needs --follow" in result.output
    assert called == []
