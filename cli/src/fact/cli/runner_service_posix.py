"""The runner's user service on Linux and macOS: a `systemd --user` unit, a LaunchAgent (`fact.cli.runner_service`)."""

import os
import plistlib
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from fact.cli.runner_service import LABEL, NAME, RUN, Service, ServiceError, ServiceState, _check, _path_env

RUNTIME_DIR_VAR = "XDG_RUNTIME_DIR"
MANAGER_WAIT_S = 10.0  # how long `install` waits for the user's systemd once lingering is on
MANAGER_POLL_S = 0.2
KILL_MODE = "KillMode=process"  # stopping the unit ends the launcher alone, never the workers (`fact.cli.runner_stop`)


def _uid() -> int:
    return os.getuid() if hasattr(os, "getuid") else 0


def _user_name(uid: int) -> str:
    """Return the account's name from the user database: `USER` still names the caller after a `su`."""
    if sys.platform == "win32":  # only tests run this there
        return str(uid)
    import pwd  # noqa: PLC0415 - POSIX only

    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


@dataclass
class SystemdService(Service):
    """
    A `systemd --user` unit, enabled for the user's manager, with lingering: it runs from boot, signed in or not.

    `systemctl --user` finds the user's systemd through `XDG_RUNTIME_DIR`, which only a login sets: after a `su` or
    `sudo -u` it is missing, or still the caller's. So each command points it at this user's own folder, and `install`
    and `start` turn lingering on first when that systemd does not run.
    """

    uid: int = field(default_factory=_uid)
    runtime_root: Path = Path("/run/user")  # systemd's, one folder per user whose manager runs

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
            f"{KILL_MODE}\n"
            "Restart=always\n"
            "RestartSec=10\n"
            "TimeoutStopSec=120\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )

    def _manager_runs(self) -> bool:
        """Whether this user's systemd runs; if so, `systemctl --user` in this process reaches it from now on."""
        runtime = self.runtime_root / str(self.uid)
        if not (runtime / "systemd" / "private").exists():  # the socket `systemctl --user` connects to
            return False
        if os.environ.get(RUNTIME_DIR_VAR) != str(runtime):
            os.environ[RUNTIME_DIR_VAR] = str(runtime)
            os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)  # the caller's, if any
        return True

    def _systemctl(self, *args: str) -> list[str]:
        self._manager_runs()
        return ["systemctl", "--user", *args]

    def _linger(self) -> bool:
        # named: without a user, loginctl takes the caller's session's, and after `sudo -u` there is none
        return RUN(["loginctl", "--no-ask-password", "enable-linger", _user_name(self.uid)]).code == 0

    def _start_manager(self) -> None:
        """Start this user's systemd by turning lingering on, or raise `ServiceError` with what an admin runs."""
        if self._linger():
            deadline = time.monotonic() + MANAGER_WAIT_S
            while time.monotonic() < deadline:
                if self._manager_runs():
                    return
                time.sleep(MANAGER_POLL_S)
        user = _user_name(self.uid)
        msg = (
            f"{user} has no systemd user session, which the runner's service needs: Linux runs one only while {user} "
            "is signed in. To keep the runner on from boot, run this once from an account with sudo:\n"
            f"    sudo loginctl enable-linger {user}\n"
            "Then run this command again."
        )
        raise ServiceError(msg)

    def install(self) -> None:
        if not self._manager_runs():
            self._start_manager()
        new = not self.definition.is_file()
        self.definition.parent.mkdir(parents=True, exist_ok=True)
        self.definition.write_text(self.unit(), encoding="utf-8")
        try:
            _check(self._systemctl("daemon-reload"))
            _check(self._systemctl("enable", f"{NAME}.service"))
        except ServiceError:
            if new:  # a unit left behind would read as installed, and the next `join` would not enable it
                self.definition.unlink(missing_ok=True)
            raise
        # best effort: without lingering it still starts at sign-in, only not before
        self._linger()

    def uninstall(self) -> None:
        RUN(self._systemctl("disable", "--now", f"{NAME}.service"))
        self.definition.unlink(missing_ok=True)
        RUN(self._systemctl("daemon-reload"))

    def start(self) -> None:
        # the unit may be there without the rest (an install that stopped halfway, lingering turned off since)
        if not self._manager_runs():
            self._start_manager()
        _check(self._systemctl("enable", "--now", f"{NAME}.service"))
        self._linger()  # best effort, as in `install`

    def stop(self) -> None:
        _check(self._systemctl("stop", f"{NAME}.service"))

    def leave_workers_on_stop(self) -> None:
        """
        Add `KillMode=process` to a unit written without it, which stops every process of the service, workers too.

        In place, the rest of the unit kept; `daemon-reload` makes the running service's next stop follow it.
        """
        try:
            text = self.definition.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        if KILL_MODE in text.splitlines() or "[Service]\n" not in text:
            return
        self.definition.write_text(text.replace("[Service]\n", f"[Service]\n{KILL_MODE}\n", 1), encoding="utf-8")
        _check(self._systemctl("daemon-reload"))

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

    uid: int = field(default_factory=_uid)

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
