"""The runner's user service on Linux and macOS: a `systemd --user` unit, a LaunchAgent (`fact.cli.runner_service`)."""

import os
import plistlib
from dataclasses import dataclass, field
from pathlib import Path

from fact.cli.runner_service import LABEL, NAME, RUN, Service, ServiceState, _check, _path_env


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
