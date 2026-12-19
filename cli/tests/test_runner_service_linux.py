"""The runner's `systemd --user` unit and the user session it needs, its OS commands faked (`RUN`)."""

# ruff: noqa: F811 - the tests take the fixtures imported from runner_service_fakes by name

import os
from collections.abc import Sequence
from pathlib import Path

import pytest
from fact.cli import runner_service_posix
from fact.cli.runner_service import Done, ServiceError, ServiceState
from fact.cli.runner_service_posix import SystemdService
from runner_service_fakes import (
    PYTHON,
    FakeOs,
    folder,  # noqa: F401 - fixture
    os_commands,  # noqa: F401 - fixture
    service_argv,
    systemd_argv,
)

UID = 1001


def _start_manager(root: Path) -> None:
    """Make the socket the user's systemd listens on, as its start does."""
    socket = root / str(UID) / "systemd" / "private"
    socket.parent.mkdir(parents=True)
    socket.touch()


@pytest.fixture
def runtime_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stand in for `/run/user`, in a shell that kept the environment of the account it came from (`su`)."""
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
    monkeypatch.setattr(runner_service_posix, "_user_name", lambda _uid: "factor")
    return tmp_path / "run user"


def test_linux_writes_a_user_unit_restarting_the_runner_enables_it_with_lingering_and_removes_it(
    folder: Path, tmp_path: Path, os_commands: FakeOs, runtime_root: Path
) -> None:
    _start_manager(runtime_root)
    service = SystemdService(folder, user_home=tmp_path / "user", python=PYTHON, uid=UID, runtime_root=runtime_root)

    service.install()

    assert Path(os.environ["XDG_RUNTIME_DIR"]) == runtime_root / str(UID)  # its own systemd, not the caller's
    assert "DBUS_SESSION_BUS_ADDRESS" not in os.environ
    unit = tmp_path / "user" / ".config" / "systemd" / "user" / "fact-runner.service"
    text = unit.read_text(encoding="utf-8")
    assert systemd_argv(text) == service_argv(folder)
    assert "Restart=always" in text
    assert "KillMode=process" in text.splitlines()  # a stop ends the launcher, never the workers
    assert "WantedBy=default.target" in text
    assert os_commands.commands == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "fact-runner.service"],
        ["loginctl", "--no-ask-password", "enable-linger", "factor"],
    ]
    os_commands.answers[("systemctl", "--user", "is-active")] = Done(0, "active\n")
    assert service.state() == ServiceState.RUNNING

    os_commands.commands.clear()
    service.uninstall()

    assert not unit.exists()
    assert ["systemctl", "--user", "disable", "--now", "fact-runner.service"] in os_commands.commands
    assert service.state() == ServiceState.NOT_INSTALLED


def test_linux_without_a_user_session_starts_one_by_lingering(
    folder: Path, tmp_path: Path, os_commands: FakeOs, runtime_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(argv: Sequence[str]) -> Done:
        if argv[0] == "loginctl" and not runtime_root.exists():
            _start_manager(runtime_root)
        return os_commands(argv)

    monkeypatch.setattr(runner_service_posix, "RUN", run)
    service = SystemdService(folder, user_home=tmp_path / "user", python=PYTHON, uid=UID, runtime_root=runtime_root)

    service.install()

    assert ["systemctl", "--user", "enable", "fact-runner.service"] in os_commands.commands


def test_linux_starting_a_unit_left_by_a_halfway_install_starts_the_user_session_and_enables_it(
    folder: Path, tmp_path: Path, os_commands: FakeOs, runtime_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `join` takes the unit for an installed service and only starts it
    def run(argv: Sequence[str]) -> Done:
        if argv[0] == "loginctl" and not runtime_root.exists():
            _start_manager(runtime_root)
        if argv[0] == "systemctl" and not runtime_root.exists():
            return Done(1, err="Failed to connect to user scope bus")
        return os_commands(argv)

    monkeypatch.setattr(runner_service_posix, "RUN", run)
    service = SystemdService(folder, user_home=tmp_path / "user", python=PYTHON, uid=UID, runtime_root=runtime_root)
    service.definition.parent.mkdir(parents=True)
    service.definition.write_text(service.unit(), encoding="utf-8")

    service.start()

    assert ["systemctl", "--user", "enable", "--now", "fact-runner.service"] in os_commands.commands


@pytest.mark.parametrize("session", [False, True])
def test_linux_an_install_that_fails_leaves_nothing_installed(
    folder: Path, tmp_path: Path, os_commands: FakeOs, runtime_root: Path, *, session: bool
) -> None:
    # else the next `join` takes the service for installed and never enables it
    if session:
        _start_manager(runtime_root)
        os_commands.answers[("systemctl", "--user", "enable")] = Done(1, err="no")
    else:
        os_commands.answers[("loginctl",)] = Done(1, err="Access denied")
    service = SystemdService(folder, user_home=tmp_path / "user", python=PYTHON, uid=UID, runtime_root=runtime_root)

    with pytest.raises(ServiceError, match="enable" if session else "sudo loginctl enable-linger"):
        service.install()

    assert service.state() == ServiceState.NOT_INSTALLED


def test_linux_a_unit_written_before_kill_mode_gets_it_in_place_once(
    folder: Path, tmp_path: Path, os_commands: FakeOs, runtime_root: Path
) -> None:
    _start_manager(runtime_root)
    service = SystemdService(folder, user_home=tmp_path / "user", python=PYTHON, uid=UID, runtime_root=runtime_root)
    old = service.unit().replace("KillMode=process\n", "").replace("Restart=always", "Restart=always\n# mine")
    service.definition.parent.mkdir(parents=True)
    service.definition.write_text(old, encoding="utf-8")

    service.leave_workers_on_stop()
    service.leave_workers_on_stop()

    text = service.definition.read_text(encoding="utf-8")
    assert text.replace("KillMode=process\n", "", 1) == old  # the rest of the unit kept
    assert "KillMode=process" in text.splitlines()
    assert os_commands.commands == [["systemctl", "--user", "daemon-reload"]]  # once, so the running service follows
