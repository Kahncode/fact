"""
What `fact runner join`, `configure` and `status` say of this machine's Docker (`connecting-a-runner.md`).

An installed runner on Linux runs a `docker` pool only on rootless Docker or Docker Desktop: a system daemon is as
powerful as root on the machine. `fact dev`'s runner takes any. On macOS and Windows Docker always runs in a virtual machine, so any passes.
"""

import getpass

from fact.cli import machine_size
from fact.core.machine_docker import DockerMode, MachineDocker, account_setup, limits_help, prepare_server
from fact.core.runner_home_files import HomeError

SYSTEM_DAEMON = (
    "Docker runs here as a system daemon, which is as powerful as root on this machine: whoever escapes a task, or "
    "takes over this account, owns the whole machine. A runner needs rootless Docker, which runs as its own account."
)


def refused(docker: MachineDocker | None) -> bool:
    """Whether no `docker` pool may run on `docker`: a system daemon, on Linux."""
    return machine_size.LINUX and docker is not None and docker.mode is DockerMode.SYSTEM


def rootless_steps() -> str:
    """Return why a system daemon is refused, and the steps that set rootless Docker up for this account."""
    account = getpass.getuser()
    leave_group = (
        f"2. Take {account} out of the docker group, if it is there, then restart the machine: leaving a group "
        "applies to new sessions only."
    )
    return "\n\n".join(
        [
            SYSTEM_DAEMON,
            "1. From an account that can use sudo (for Debian and Ubuntu):",
            prepare_server(account),
            leave_group,
            f"{{ ! id -nG {account} | grep -qw docker || sudo gpasswd -d {account} docker; }}",
            f"3. As {account} (`sudo -iu {account}`):",
            account_setup(account),
            "Docker's own guide: https://docs.docker.com/engine/security/rootless/",
        ]
    )


def described(docker: MachineDocker | None) -> str:
    """Say how Docker runs, in a few words."""
    if docker is None:
        return "does not answer"
    if docker.mode is DockerMode.ROOTLESS:
        return "rootless"
    if docker.mode is DockerMode.DESKTOP:
        return "Docker Desktop"
    return "a system daemon, as powerful as root on this machine" if machine_size.LINUX else "in a virtual machine"


def limits_notice(docker: MachineDocker | None) -> str:
    """Name the limits this account's Docker cannot apply, with the commands that fix it; "" when it applies all."""
    if docker is None or docker.mode is not DockerMode.ROOTLESS or not docker.missing_limits:
        return ""
    return (
        f"Docker cannot apply the {', '.join(docker.missing_limits)} limit(s) of a task's container, so no task can "
        f"start. From an account that can use sudo:\n\n{limits_help()}"
    )


def check_docker_pool(pool: str, *, any_docker: bool = False) -> MachineDocker | None:
    """Return this machine's Docker (None: it does not answer); `HomeError`, with the steps, when it is refused."""
    docker = machine_size.docker()
    if refused(docker) and not any_docker:
        msg = (
            f"{pool} cannot run in Docker on this machine yet.\n{rootless_steps()}\n\nThen run the same command again."
        )
        raise HomeError(msg)
    return docker


def status_notices(docker: MachineDocker | None, *, any_docker: bool = False) -> list[str]:
    """Return what `status` adds once, after the pools: the steps for a refused Docker, or for limits it misses."""
    notice = rootless_steps() if refused(docker) and not any_docker else limits_notice(docker)
    return ["", *notice.splitlines()] if notice else []
