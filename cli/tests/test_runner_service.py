"""
The runner's user service on each platform: the definition it writes and the OS commands it runs, faked (`RUN`).
"""

import plistlib
from collections.abc import Sequence
from pathlib import Path

import pytest
from fact.cli import runner_service
from fact.cli.runner_service import Done, LaunchAgent, ScheduledTask, ServiceState, SystemdService

PYTHON = Path("/tools/fact-cli/bin/python")
ROUNDS = 3


class FakeOs:
    """Records each command; answers from `answers` by the command's first words, else success."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.answers: dict[tuple[str, ...], Done] = {}
        self.seen: dict[str, str] = {}  # a file's text at the moment a command read it

    def __call__(self, argv: Sequence[str]) -> Done:
        argv = list(argv)
        self.commands.append(argv)
        if "/XML" in argv:
            self.seen["xml"] = Path(argv[argv.index("/XML") + 1]).read_text(encoding="utf-16")
        for prefix, done in self.answers.items():
            if tuple(argv[: len(prefix)]) == prefix:
                return done
        return Done(0)


@pytest.fixture
def os_commands(monkeypatch: pytest.MonkeyPatch) -> FakeOs:
    fake = FakeOs()
    monkeypatch.setattr(runner_service, "RUN", fake)
    return fake


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "runner home"


def _service_argv(folder: Path) -> list[str]:
    return [str(PYTHON), "-m", "fact.cli.main", "runner", "--service-home", str(folder)]


def test_linux_writes_a_user_unit_restarting_the_runner_enables_it_with_lingering_and_removes_it(
    folder: Path, tmp_path: Path, os_commands: FakeOs, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    service = SystemdService(folder, user_home=tmp_path / "user", python=PYTHON)

    service.install()

    unit = tmp_path / "user" / ".config" / "systemd" / "user" / "fact-runner.service"
    text = unit.read_text(encoding="utf-8")
    # quoted as the unit quotes them: a Windows path's backslashes are doubled
    command = " ".join(runner_service._systemd_quote(a) for a in _service_argv(folder))  # noqa: SLF001
    assert f"ExecStart={command}" in text
    assert "Restart=always" in text
    assert "WantedBy=default.target" in text
    assert os_commands.commands == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "fact-runner.service"],
        ["loginctl", "enable-linger"],
    ]
    os_commands.answers[("systemctl", "--user", "is-active")] = Done(0, "active\n")
    assert service.state() == ServiceState.RUNNING

    os_commands.commands.clear()
    service.uninstall()

    assert not unit.exists()
    assert ["systemctl", "--user", "disable", "--now", "fact-runner.service"] in os_commands.commands
    assert service.state() == ServiceState.NOT_INSTALLED


def test_macos_writes_a_launch_agent_kept_alive_and_removes_it(
    folder: Path, tmp_path: Path, os_commands: FakeOs
) -> None:
    service = LaunchAgent(folder, user_home=tmp_path / "user", python=PYTHON, uid=501)

    service.install()

    plist = tmp_path / "user" / "Library" / "LaunchAgents" / "dev.sofact.runner.plist"
    agent = plistlib.loads(plist.read_bytes())
    assert agent["ProgramArguments"] == _service_argv(folder)
    assert (agent["RunAtLoad"], agent["KeepAlive"]) == (True, True)
    assert os_commands.commands == []  # loaded at the next sign-in, or by `start`

    os_commands.answers[("launchctl", "print")] = Done(113)  # not loaded
    service.start()
    assert os_commands.commands[-1] == ["launchctl", "bootstrap", "gui/501", str(plist)]

    service.uninstall()

    assert not plist.exists()
    assert ["launchctl", "bootout", "gui/501/dev.sofact.runner"] in os_commands.commands


def test_windows_registers_a_scheduled_task_at_logon_and_deletes_it(folder: Path, os_commands: FakeOs) -> None:
    service = ScheduledTask(folder, python=PYTHON, user="PC\\ada")

    service.install()

    create = os_commands.commands[-1]
    assert create[:4] == ["schtasks", "/Create", "/TN", "fact-runner"]
    xml = os_commands.seen["xml"]
    assert "<LogonTrigger>" in xml
    assert "<UserId>PC\\ada</UserId>" in xml
    assert "<LogonType>InteractiveToken</LogonType>" in xml
    assert "<RestartOnFailure>" in xml
    assert "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in xml
    assert f"<Command>{PYTHON}</Command>" in xml
    assert f'--service-home "{folder}"' in xml  # its path has a space: one argument

    os_commands.answers[("schtasks", "/Query")] = Done(0, '"\\fact-runner","N/A","Running"\n')
    assert service.state() == ServiceState.RUNNING

    service.uninstall()

    assert ["schtasks", "/Delete", "/TN", "fact-runner", "/F"] in os_commands.commands
    assert not service.definition.exists()
    os_commands.answers[("schtasks", "/Query")] = Done(1, err="ERROR: The system cannot find the file specified.")
    assert service.state() == ServiceState.NOT_INSTALLED


def test_windows_keeps_the_runner_running_again_after_each_exit() -> None:
    # Task Scheduler does not restart a program that exits: the task's process does
    started: list[list[str]] = []
    pauses: list[float] = []

    def start(argv: Sequence[str]) -> int:
        started.append(list(argv))
        return len(started) - 1  # exits 0, then fails

    runner_service.keep_running(
        ["python.exe", "-m", "fact.cli.main", "runner"], start=start, pause=pauses.append, rounds=ROUNDS
    )

    assert len(started) == ROUNDS
    assert pauses == [runner_service.RESTART_PAUSE_S] * ROUNDS


def test_windows_runs_the_runner_with_the_console_python_beside_pythonw(tmp_path: Path) -> None:
    # `pythonw.exe` has no console: each console program the runner starts would open a window
    (tmp_path / "python.exe").touch()

    argv = runner_service.runner_argv(tmp_path / "pythonw.exe")

    assert argv == [str(tmp_path / "python.exe"), "-m", "fact.cli.main", "runner"]
