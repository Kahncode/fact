"""
The runner as a user service: it starts at sign-in and restarts when it exits (`connecting-a-runner.md`, A user service).

A user service, never a system one, since Docker Desktop and the Claude login are the user's: a Scheduled Task at
logon on Windows (`schtasks`, its definition an XML file it reads once), a LaunchAgent on macOS
(`~/Library/LaunchAgents/dev.sofact.runner.plist`, `launchctl`), a `systemd --user` unit on Linux
(`~/.config/systemd/user/fact-runner.service`, `systemctl --user`, with lingering so it runs without a session open).
Each runs `fact runner --service-home <runner home>` with this `fact`'s Python (`service_argv`): the runner reads the
home's `fact.yaml` and `.env` and writes its output to `<home>/run/runner-service.log` (`fact.cli.runner.serve_home`).

Every OS command is an argument list run through `RUN`, which the tests replace.
"""

import os
import shlex
import subprocess
import sys
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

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
