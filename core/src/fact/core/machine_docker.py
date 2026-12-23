"""
How this machine's Docker runs, whether it can apply a sandbox's limits, and the commands that fix either.

`read_docker` reads one `docker info` (`DOCKER_INFO`), run by the caller: `fact runner join`, `configure` and `status`,
and the runner. The steps that set rootless Docker up are the text files of `rootless_docker/`, `<account>` standing
for the runner's account: the one text of the CLI and of the UI's Connect a runner
(`docs/spec/connecting-a-runner.md`, Docker on a Linux server).
"""

import json
import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

DOCKER_INFO = ("docker", "info", "--format", "{{json .}}")
ROOTLESS_FOLDER = Path(__file__).parent / "rootless_docker"
LIMITS = {"CpuCfsQuota": "CPU", "MemoryLimit": "memory", "PidsLimit": "process"}  # `docker info`'s field: the limit


class DockerMode(StrEnum):
    """How the machine's Docker runs."""

    ROOTLESS = "rootless"  # as the account itself
    DESKTOP = "docker_desktop"  # in Docker Desktop's virtual machine
    SYSTEM = "system"  # a daemon of the system, as root


@dataclass(frozen=True)
class MachineDocker:
    mode: DockerMode
    cpus: int
    memory_bytes: int
    missing_limits: tuple[str, ...] = ()  # the limits it cannot apply, among `LIMITS`' values


def read_docker(info: str | None) -> MachineDocker | None:
    """Read what `DOCKER_INFO` printed (None: it failed); None when the daemon did not answer."""
    try:
        data = json.loads(info or "")
        if data.get("ServerErrors"):  # an older client exits 0 without its daemon
            return None
        return MachineDocker(
            mode=_mode(data),
            cpus=int(data["NCPU"]),
            memory_bytes=int(data["MemTotal"]),
            missing_limits=tuple(name for field, name in LIMITS.items() if data.get(field) is False),
        )
    except ValueError, KeyError, TypeError, AttributeError:
        return None


def _mode(data: dict[str, object]) -> DockerMode:
    options = data.get("SecurityOptions")
    if isinstance(options, list) and any("name=rootless" in str(option).split(",") for option in options):
        return DockerMode.ROOTLESS
    return DockerMode.DESKTOP if data.get("OperatingSystem") == "Docker Desktop" else DockerMode.SYSTEM


def prepare_server(account: str) -> str:
    """Return the commands a person with `sudo` runs: Docker's rootless parts, and `account` made ready for them."""
    return _steps("prepare_server.txt", account)


def account_setup(account: str) -> str:
    """Return the commands `account` runs then: they start its own rootless Docker."""
    return _steps("account.txt", account)


def _steps(name: str, account: str) -> str:
    return (ROOTLESS_FOLDER / name).read_text(encoding="utf-8").strip().replace("<account>", account)


def limits_help(uid: int | None = None) -> str:
    """
    Return the commands that let the Docker of the account `uid` (this process's by default) apply every limit.

    They give the controllers to that account alone (`user@<uid>.service.d`), never to every user.
    """
    uid = _own_uid() if uid is None else uid
    folder = f"/etc/systemd/system/user@{uid}.service.d"
    new_session = (
        "Then start a new session of the account: sign out and in again, or restart the machine if its services "
        "stay on with nobody signed in, as on a server."
    )
    return "\n".join(
        [
            "# A folder for a setting of this account's sessions alone, no other user's",
            f"sudo mkdir -p {folder} &&",
            "# Lets the account limit the CPU, memory and processes of what it runs, as Docker does for each run",
            rf"printf '[Service]\nDelegate=cpu memory pids\n' | sudo tee {folder}/delegate.conf >/dev/null &&",
            "# Has the system read the new setting",
            "sudo systemctl daemon-reload",
            "",
            new_session,
        ]
    )


def _own_uid() -> int:
    return os.getuid() if hasattr(os, "getuid") else 0  # Windows has none, nor a use for the commands
