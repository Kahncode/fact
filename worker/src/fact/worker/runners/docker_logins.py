"""
The machine's harness logins in a `docker` pool's containers: each login's folder, bind mounted, read and written there.

A login (`codex/auth.json` in the runner home, or the pool's own: `fact.core.runner_home.held_login`) is one file the
agent's CLI refreshes, taking a lock beside it, so the container gets the folder that holds both and never a copy
(`docs/spec/harnesses.md`, A subscription or an API key). The file alone could not be mounted: a refresh replaces it.
It is fact's one bind mount. A container gets the logins its pool's sessions sign in with when it is made; one made
before the person signed in has none, and its session ends a runner configuration error.

The container's user must read and write that folder. On rootless Docker the runner's account is the container's root,
so another user's: `share` then gives the folder and its files to the user's group, from a container that mounts it
alone. A refresh made in a container leaves a file only that user reads, which a `local` pool's session cannot use: on
such a machine each of the two pools needs a login of its own.
"""

from collections.abc import Sequence
from pathlib import Path, PurePath, PurePosixPath

from fact.core.harness_spec import HARNESS_LOGINS
from fact.core.logging import get_logger
from fact.core.runner_home import held_login
from fact.core.sandbox_contract import SANDBOX_UID
from fact.worker.runners import docker_cli, docker_exec
from fact.worker.runners.base import ExecExit
from fact.worker.runners.docker_exec import ExecOptions

log = get_logger(__name__)

CHECK_S = 60.0
LOGINS = PurePosixPath("/opt/fact-runner/logins")  # where each login's folder is mounted, by the folder's name
# `$0` the login in the container, as its user: its folder is not there (nothing to share), or all of it can be used
USABLE = 'd=$(dirname "$0"); [ -d "$d" ] || exit 0; [ -r "$0" ] && [ -w "$d" ] && { [ ! -e "$0.lock" ] || [ -w "$0.lock" ]; }'
# as root in a container of its own: `$1` the group; a link is never followed
_SHARE = (
    'cd "$0" && chgrp "$1" . && chmod 0770 . && for f in "$2" "$2.lock"; do'
    ' if [ -f "$f" ] && [ ! -L "$f" ]; then chgrp "$1" "$f" && chmod 0660 "$f" || exit 1; fi; done'
)


def pool_logins(pool: str) -> list[Path]:
    """Return the login files that sign the sessions of `pool` in on this machine, one per harness at most."""
    return [path for file in sorted(HARNESS_LOGINS.values()) if (path := held_login(pool, file)) is not None]


def in_container(login: PurePath) -> PurePosixPath:
    """Return where a container finds `login`."""
    return LOGINS / login.parent.name / login.name


def bind_mount(folder: PurePath, target: PurePosixPath) -> str:
    """Return `--mount`'s value for `folder`, in its own platform's form: CSV fields, so the path's is quoted."""
    source = f"source={folder}".replace('"', '""')
    return f'type=bind,"{source}",target={target}'


def pool_mounts(pool: str) -> list[str]:
    """Return the `docker run` arguments mounting the logins of `pool`."""
    return mount_args(pool_logins(pool))


def mount_args(logins: Sequence[PurePath]) -> list[str]:
    """Return the `docker run` arguments mounting each login's folder."""
    return [arg for p in logins for arg in ("--mount", bind_mount(p.parent, in_container(p).parent))]


async def reach(container: str, login: Path) -> str:
    """Return where `container` finds `login`, shared with its user first when it cannot use it."""
    path = str(in_container(login))
    code = -1
    argv = [docker_cli.SH, "-c", USABLE, path]
    async for item in docker_exec.exec_stream(container, argv, docker_cli.WORKSPACE, {}, ExecOptions(CHECK_S)):
        if isinstance(item, ExecExit):
            code = item.exit_code
    if code != 0:
        await share(container, login)
    return path


async def share(container: str, login: Path) -> None:
    """Let the user of `container` read and write the folder of `login`; `RunnerError` when it cannot be done."""
    image = (await docker_cli.docker_ok(["inspect", "--format", "{{.Image}}", container]))[0].strip()
    target = in_container(login).parent
    caps = [arg for cap in ("CHOWN", "DAC_OVERRIDE", "FOWNER") for arg in ("--cap-add", cap)]
    run = ["run", "--rm", "--network", "none", "--user", "root", "--cap-drop", "ALL", *caps]
    run += ["--security-opt", "no-new-privileges", *mount_args([login]), "--entrypoint", docker_cli.SH, image]
    await docker_cli.docker_ok([*run, "-c", _SHARE, str(target), str(SANDBOX_UID), login.name])
    log.info("harness_login_shared", container=container, folder=str(login.parent))
