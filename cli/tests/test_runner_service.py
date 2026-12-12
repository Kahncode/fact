"""
The runner's user service on each platform: the definition it writes and the OS commands it runs, faked (`RUN`).
"""

import plistlib
import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

import pytest
from fact.cli import runner_service, runner_service_posix, runner_service_windows
from fact.cli.runner_service import Done, Service, ServiceState
from fact.cli.runner_service_posix import LaunchAgent, SystemdService
from fact.cli.runner_service_windows import ScheduledTask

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
    monkeypatch.setattr(runner_service_posix, "RUN", fake)
    monkeypatch.setattr(runner_service_windows, "RUN", fake)
    return fake


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "runner home"


def _service_argv(folder: Path) -> list[str]:
    return [str(PYTHON), "-m", "fact.cli.main", "runner", "--service-home", str(folder)]


_SYSTEMD_WORD = re.compile(r'"((?:[^"\\%]|\\[\\"]|%%)*)"')


def _systemd_argv(unit: str) -> list[str]:
    """
    Read back a unit's `ExecStart=` as systemd splits it: quoted words, backslash escapes, `%%` for `%`.

    Strict: a backslash escapes only a backslash or a quote, and a lone backslash or `%` would be an escape or a specifier to systemd, so it fails here.
    """
    line = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
    args: list[str] = []
    rest = line.removeprefix("ExecStart=")
    while rest:
        word = _SYSTEMD_WORD.match(rest)
        assert word, f"not a quoted systemd word: {rest!r}"
        args.append(re.sub(r"\\(.)|%(%)", lambda m: m.group(1) or m.group(2), word.group(1)))
        rest = rest[word.end() :].removeprefix(" ")
    return args


def _windows_argv(command_line: str) -> list[str]:
    """Split a Windows command line as `CommandLineToArgvW` does (the rules `subprocess.list2cmdline` writes for)."""
    args: list[str] = []
    arg, quoted, slashes, started = "", False, 0, False
    for char in command_line:
        if char == "\\":
            slashes += 1
            continue
        if char == '"':
            arg += "\\" * (slashes // 2)
            if slashes % 2:
                arg += '"'
            else:
                quoted = not quoted
            slashes, started = 0, True
            continue
        arg += "\\" * slashes
        slashes = 0
        if char in " \t" and not quoted:
            if started or arg:
                args.append(arg)
            arg, started = "", False
        else:
            arg += char
            started = True
    arg += "\\" * slashes
    if started or arg:
        args.append(arg)
    return args


def _task_argv(xml: str) -> tuple[list[str], str]:
    """Read back a Scheduled Task's command line, program first, and its working folder."""
    namespace = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    task = ET.fromstring(xml)  # noqa: S314 - the XML runner_service wrote
    exec_ = task.find("t:Actions/t:Exec", namespace)
    assert exec_ is not None
    command, arguments, folder = (
        exec_.findtext(f"t:{name}", "", namespace) for name in ("Command", "Arguments", "WorkingDirectory")
    )
    return [command, *_windows_argv(arguments)], folder


# A Windows-shaped and a POSIX-shaped runner home and Python, each with a space: the Linux run checks both spellings.
SHAPED = [
    pytest.param(
        PureWindowsPath(r"C:\Users\Ada Lovelace\AppData\Local\fact"),
        PureWindowsPath(r"C:\Users\Ada Lovelace\AppData\Roaming\uv\tools\fact-cli\Scripts\python.exe"),
        id="windows",
    ),
    pytest.param(
        PurePosixPath("/home/ada lovelace/.local/share/fact"),
        PurePosixPath("/home/ada lovelace/.local/share/uv/tools/fact-cli/bin/python"),
        id="posix",
    ),
]


def _definition_argv(service: Service) -> list[str]:
    """Read back the command a service's written definition runs."""
    if isinstance(service, SystemdService):
        return _systemd_argv(service.unit())
    if isinstance(service, LaunchAgent):
        return plistlib.loads(service.plist())["ProgramArguments"]
    assert isinstance(service, ScheduledTask)
    return _task_argv(service.xml())[0]


@pytest.mark.parametrize("platform", [SystemdService, LaunchAgent, ScheduledTask])
@pytest.mark.parametrize(("home", "python"), SHAPED)
def test_each_definition_reads_back_as_the_python_and_home_it_was_given(
    platform: type[Service], home: PurePath, python: PurePath
) -> None:
    service = platform(home, user_home=home, python=python)

    argv = _definition_argv(service)

    shape = type(home)
    assert shape(argv[0]) == python
    assert argv[1:-1] == ["-m", "fact.cli.main", "runner", "--service-home"]
    assert shape(argv[-1]) == home
    if isinstance(service, ScheduledTask):
        assert shape(_task_argv(service.xml())[1]) == home


def test_linux_writes_a_user_unit_restarting_the_runner_enables_it_with_lingering_and_removes_it(
    folder: Path, tmp_path: Path, os_commands: FakeOs, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    service = SystemdService(folder, user_home=tmp_path / "user", python=PYTHON)

    service.install()

    unit = tmp_path / "user" / ".config" / "systemd" / "user" / "fact-runner.service"
    text = unit.read_text(encoding="utf-8")
    assert _systemd_argv(text) == _service_argv(folder)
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
    argv, working = _task_argv(xml)
    assert argv == _service_argv(folder)  # its path has a space: still one argument
    assert Path(working) == folder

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
