"""
The runner as a user service: it starts at sign-in and restarts when it exits (`docs/spec/19-cloud.md`, A user service).

A user service, never a system one, since Docker Desktop and the Claude login are the user's: a Scheduled Task at
logon on Windows (`schtasks`, its definition an XML file it reads once), a LaunchAgent on macOS
(`~/Library/LaunchAgents/dev.sofact.runner.plist`, `launchctl`), a `systemd --user` unit on Linux
(`~/.config/systemd/user/fact-runner.service`, `systemctl --user`, with lingering so it runs without a session open).
Each runs `fact runner --service-home <runner home>` with this `fact`'s Python (`service_argv`): the runner reads the
home's `fact.yaml` and `.env` and writes its output to `<home>/run/runner-service.log` (`fact.cli.runner.serve_home`).

Every OS command is an argument list run through `RUN`, which the tests replace.
"""

import csv
import os
import plistlib
import shlex
import subprocess
import sys
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from xml.sax.saxutils import escape

NAME = "fact-runner"  # the Scheduled Task's and the systemd unit's name
LABEL = "dev.sofact.runner"  # the LaunchAgent's label
SERVICE_LOG = "run/runner-service.log"  # in the runner home
OS_TIMEOUT_S = 60
RESTART_PAUSE_S = 10  # between the runner's exit and its next start, as `RestartSec` and `ThrottleInterval`


class ServiceState(StrEnum):
    """What `fact runner status` says of the service."""

    RUNNING = "running"
    STOPPED = "stopped"
    NOT_INSTALLED = "not installed"
    UNAVAILABLE = "unavailable"  # the OS command is missing or failed


@dataclass(frozen=True)
class Done:
    """What an OS command answered."""

    code: int
    out: str = ""
    err: str = ""


def _run(argv: Sequence[str]) -> Done:
    try:
        result = subprocess.run(  # noqa: S603 - an argument list, no shell
            list(argv),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=OS_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Done(127, err=str(exc))
    return Done(result.returncode, result.stdout or "", result.stderr or "")


RUN: Callable[[Sequence[str]], Done] = _run  # tests put a stand-in here


class ServiceError(RuntimeError):
    """What the service cannot do, said to the person."""


def _check(argv: Sequence[str]) -> Done:
    done = RUN(argv)
    if done.code != 0:
        msg = f"`{shlex.join(argv)}` failed ({done.code}): {(done.err or done.out).strip()}"
        raise ServiceError(msg)
    return done


def service_argv(folder: Path, python: Path | None = None) -> list[str]:
    """Return the command the service runs: `fact runner` on the runner home `folder`, with this `fact`'s Python."""
    return [str(python or Path(sys.executable)), "-m", "fact.cli.main", "runner", "--service-home", str(folder)]


@dataclass
class Service(ABC):
    """One platform's user service for the runner of the home `folder`."""

    folder: Path  # the runner home
    user_home: Path = field(default_factory=Path.home)
    python: Path | None = None  # default: this process's

    def argv(self) -> list[str]:
        return service_argv(self.folder, self.python)

    @property
    @abstractmethod
    def definition(self) -> Path:
        """Where the service's definition is written."""

    @abstractmethod
    def install(self) -> None:
        """Write the service's definition and register it to start at sign-in (not started)."""

    @abstractmethod
    def uninstall(self) -> None:
        """Stop the service if it runs and remove its definition."""

    @abstractmethod
    def start(self) -> None:
        """Start the service now."""

    @abstractmethod
    def stop(self) -> None:
        """Stop the service now; it starts again at the next sign-in."""

    @abstractmethod
    def state(self) -> ServiceState:
        """Return whether the service is installed and running."""

    def installed(self) -> bool:
        return self.state() not in {ServiceState.NOT_INSTALLED, ServiceState.UNAVAILABLE}


def _path_env() -> str:
    """Return the `PATH` the service runs with: this one, so it finds `uv`, `git` and `docker` as the person does."""
    return os.environ.get("PATH", "")


@dataclass
class SystemdService(Service):
    """A `systemd --user` unit, enabled for the user's manager, with lingering: it runs from boot, signed in or not."""

    @property
    def definition(self) -> Path:
        config = os.environ.get("XDG_CONFIG_HOME")
        base = Path(config) if config else self.user_home / ".config"
        return base / "systemd" / "user" / f"{NAME}.service"

    def unit(self) -> str:
        command = " ".join(_systemd_quote(a) for a in self.argv())
        return (
            "[Unit]\n"
            "Description=fact runner\n"
            "After=network-online.target\n"
            "Wants=network-online.target\n\n"
            "[Service]\n"
            f"ExecStart={command}\n"
            f"Environment={_systemd_quote('PATH=' + _path_env())}\n"
            "Restart=always\n"
            "RestartSec=10\n"
            "TimeoutStopSec=120\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )

    def _systemctl(self, *args: str) -> list[str]:
        return ["systemctl", "--user", *args]

    def install(self) -> None:
        self.definition.parent.mkdir(parents=True, exist_ok=True)
        self.definition.write_text(self.unit(), encoding="utf-8")
        _check(self._systemctl("daemon-reload"))
        _check(self._systemctl("enable", f"{NAME}.service"))
        # best effort: without lingering it still starts at sign-in, only not before
        RUN(["loginctl", "enable-linger"])

    def uninstall(self) -> None:
        RUN(self._systemctl("disable", "--now", f"{NAME}.service"))
        self.definition.unlink(missing_ok=True)
        RUN(self._systemctl("daemon-reload"))

    def start(self) -> None:
        _check(self._systemctl("start", f"{NAME}.service"))

    def stop(self) -> None:
        _check(self._systemctl("stop", f"{NAME}.service"))

    def state(self) -> ServiceState:
        if not self.definition.is_file():
            return ServiceState.NOT_INSTALLED
        done = RUN(self._systemctl("is-active", f"{NAME}.service"))
        if done.code == 127:  # noqa: PLR2004 - no systemctl
            return ServiceState.UNAVAILABLE
        return ServiceState.RUNNING if done.out.strip() in {"active", "activating"} else ServiceState.STOPPED


def _systemd_quote(arg: str) -> str:
    """Quote `arg` for a unit's command line (double quotes, backslash escapes, `%` doubled)."""
    escaped = arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'"{escaped}"'


@dataclass
class LaunchAgent(Service):
    """A LaunchAgent: launchd starts it at sign-in (`RunAtLoad`) and again whenever it exits (`KeepAlive`)."""

    uid: int = field(default_factory=lambda: os.getuid() if hasattr(os, "getuid") else 0)

    @property
    def definition(self) -> Path:
        return self.user_home / "Library" / "LaunchAgents" / f"{LABEL}.plist"

    def plist(self) -> bytes:
        return plistlib.dumps(
            {
                "Label": LABEL,
                "ProgramArguments": self.argv(),
                "RunAtLoad": True,
                "KeepAlive": True,
                "ThrottleInterval": 10,
                "EnvironmentVariables": {"PATH": _path_env()},
                "ProcessType": "Background",
            }
        )

    @property
    def _domain(self) -> str:
        return f"gui/{self.uid}"

    def install(self) -> None:
        self.definition.parent.mkdir(parents=True, exist_ok=True)
        self.definition.write_bytes(self.plist())

    def uninstall(self) -> None:
        RUN(["launchctl", "bootout", f"{self._domain}/{LABEL}"])
        self.definition.unlink(missing_ok=True)

    def start(self) -> None:
        if self._loaded():
            _check(["launchctl", "kickstart", f"{self._domain}/{LABEL}"])
        else:  # loading it starts it (`RunAtLoad`)
            _check(["launchctl", "bootstrap", self._domain, str(self.definition)])

    def stop(self) -> None:
        if self._loaded():  # unloaded, `KeepAlive` no longer starts it; the next sign-in loads it again
            _check(["launchctl", "bootout", f"{self._domain}/{LABEL}"])

    def _loaded(self) -> bool:
        return RUN(["launchctl", "print", f"{self._domain}/{LABEL}"]).code == 0

    def state(self) -> ServiceState:
        if not self.definition.is_file():
            return ServiceState.NOT_INSTALLED
        done = RUN(["launchctl", "print", f"{self._domain}/{LABEL}"])
        if done.code == 127:  # noqa: PLR2004 - no launchctl
            return ServiceState.UNAVAILABLE
        running = done.code == 0 and "state = running" in done.out
        return ServiceState.RUNNING if running else ServiceState.STOPPED


def _windows_user() -> str:
    user = os.environ.get("USERNAME", "")
    domain = os.environ.get("USERDOMAIN")
    return f"{domain}\\{user}" if domain else user


@dataclass
class ScheduledTask(Service):
    """
    A Scheduled Task at the user's logon, run with their own token.

    Task Scheduler restarts it only when it fails to launch, never when it exits: the task's process keeps the runner
    itself, starting it again whenever it exits (`keep_running`).

    Its definition is the XML `schtasks /Create /XML` reads; the copy kept in the runner home (`definition`) is what
    was registered, removed with it.
    """

    user: str = field(default_factory=_windows_user)

    @property
    def definition(self) -> Path:
        return self.folder / "run" / f"{NAME}.xml"

    def command(self) -> tuple[str, str]:
        """Return the task's program and its arguments: `pythonw.exe` beside the Python, so no console window opens."""
        argv = self.argv()
        python = Path(argv[0])
        windowless = python.with_name("pythonw.exe")
        program = str(windowless) if python.name.lower() == "python.exe" and windowless.is_file() else argv[0]
        return program, subprocess.list2cmdline(argv[1:])

    def xml(self) -> str:
        program, arguments = self.command()
        user = escape(self.user)
        return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>fact runner: serves this machine's pools (fact runner status)</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(program)}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(str(self.folder))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""

    def install(self) -> None:
        self.definition.parent.mkdir(parents=True, exist_ok=True)
        self.definition.write_text(self.xml(), encoding="utf-16")
        _check(["schtasks", "/Create", "/TN", NAME, "/XML", str(self.definition), "/F"])

    def uninstall(self) -> None:
        RUN(["schtasks", "/End", "/TN", NAME])
        RUN(["schtasks", "/Delete", "/TN", NAME, "/F"])
        self.definition.unlink(missing_ok=True)

    def start(self) -> None:
        _check(["schtasks", "/Run", "/TN", NAME])

    def stop(self) -> None:
        _check(["schtasks", "/End", "/TN", NAME])

    def state(self) -> ServiceState:
        done = RUN(["schtasks", "/Query", "/TN", NAME, "/FO", "CSV", "/NH"])
        if done.code == 127:  # noqa: PLR2004 - no schtasks
            return ServiceState.UNAVAILABLE
        if done.code != 0:
            return ServiceState.NOT_INSTALLED
        rows = [r for r in csv.reader(done.out.splitlines()) if len(r) >= 3]  # noqa: PLR2004 - name, next run, status
        running = any(r[2].strip().lower() == "running" for r in rows)
        return ServiceState.RUNNING if running else ServiceState.STOPPED


def service_for(folder: Path, platform: str | None = None) -> Service:
    """Return this platform's user service for the runner of the home `folder`."""
    platform = platform or sys.platform
    if platform == "win32":
        return ScheduledTask(folder)
    if platform == "darwin":
        return LaunchAgent(folder)
    return SystemdService(folder)


def keep_running(
    argv: Sequence[str],
    *,
    start: Callable[[Sequence[str]], int] | None = None,
    pause: Callable[[float], None] = time.sleep,
    rounds: int | None = None,
) -> None:
    """
    Run `argv` and run it again `RESTART_PAUSE_S` after each exit, `rounds` times (default: until killed).

    The Scheduled Task's process on Windows (`fact runner --service-home`): Task Scheduler does not restart a program
    that exits, as systemd's `Restart=always` and launchd's `KeepAlive` do.
    """
    start = start or start_hidden
    done = 0
    while rounds is None or done < rounds:
        code = start(argv)
        _say(f"fact runner service: the runner exited ({code}), starting it again in {RESTART_PAUSE_S} s")
        pause(RESTART_PAUSE_S)
        done += 1


def _say(line: str) -> None:
    """Write `line` to the service log (this process's stdout)."""
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def runner_argv(python: Path | None = None) -> list[str]:
    """
    Return the command `keep_running` runs: `fact runner` with the console Python beside this one.

    The service's `pythonw.exe` has no console, so each console program it started (the runner, its version's Python,
    git, uv, docker) would open a window of its own; `python.exe` started with `CREATE_NO_WINDOW` gets a console with
    no window, which every process it starts shares.
    """
    python = python or Path(sys.executable)
    console = python.with_name("python.exe")
    if python.name.lower() == "pythonw.exe" and console.is_file():
        python = console
    return [str(python), "-m", "fact.cli.main", "runner"]


def start_hidden(argv: Sequence[str]) -> int:
    """Run `argv` with no console window, its output in this process's stdout, killed with this process; its code."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(  # noqa: S603 - an argument list, no shell
            list(argv), stdin=subprocess.DEVNULL, stdout=sys.stdout, stderr=subprocess.STDOUT, creationflags=flags
        )
    except OSError as exc:
        _say(f"fact runner service: cannot start the runner: {exc}")
        return 127
    _kill_with_this_process(proc)
    return proc.wait()


def _kill_with_this_process(proc: subprocess.Popen[bytes]) -> None:
    """
    Put `proc` in a job object closed with this process, so `schtasks /End` stops the runner with it (best effort).

    Windows only; elsewhere the service manager stops the whole service.
    """
    if sys.platform != "win32":
        return
    import ctypes  # noqa: PLC0415 - Windows only
    from ctypes import wintypes  # noqa: PLC0415

    class Basic(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class Extended(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", Basic),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kill_on_job_close, extended_limit_information = 0x2000, 9
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return
    info = Extended()
    info.BasicLimitInformation.LimitFlags = kill_on_job_close
    kernel32.SetInformationJobObject(
        wintypes.HANDLE(job), extended_limit_information, ctypes.byref(info), ctypes.sizeof(info)
    )
    # the job's handle stays open for this process's life: closed when it ends, it kills the runner's processes
    kernel32.AssignProcessToJobObject(wintypes.HANDLE(job), wintypes.HANDLE(int(proc._handle)))  # noqa: SLF001
