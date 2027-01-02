"""
Whether this machine's Docker starts a container, tried with one: what `docker info` does not say.

Run only when something suggests it does not (`docker_watch.py`: a command that hung or failed, a pool already held, a
runner's start) and around an image build (`sandbox_builds.py`), never on a timer while all is well.

The container is of an image fact built, so nothing is pulled. On a machine that has none yet the check passes: there
is nothing to start, and the build that makes the first one says what is wrong. An image can be removed between the list
and the run: the check then tries the next one, and passes when all are gone.
"""

import os
from collections.abc import Container
from pathlib import Path

from fact.core.logging import get_logger
from fact.core.sandboxes import LABEL_SANDBOX
from fact.worker import sandboxes
from fact.worker.sandboxes import TAIL_LINES, DockerUnavailableError

log = get_logger(__name__)

CHECK_TIMEOUT_S = 30.0  # of each command: a container starts in under a second
TIMED_OUT = -1
REFUSED = 125  # `docker run` created no container
STARTED = (0, 126, 127)  # 126, 127: Docker got as far as starting it, in an image without `/bin/sh`


class ContainersFailError(DockerUnavailableError):
    """`docker info` may answer, but no container starts."""


async def _ask(args: list[str], cwd: Path, accepted: Container[int] | None = None) -> list[str]:
    """Run `docker <args>`; `ContainersFailError` when it hangs or exits with none of `accepted` (None: any will do)."""
    code, lines = await sandboxes.docker(args, cwd, CHECK_TIMEOUT_S)
    if code != TIMED_OUT and (accepted is None or code in accepted):
        return lines
    raise _containers_fail(args, code, lines)


def _containers_fail(args: list[str], code: int, lines: list[str]) -> ContainersFailError:
    """Return the error for `docker <args>`, which hung or exited with `code`."""
    detail = f"no answer in {CHECK_TIMEOUT_S:.0f} s" if code == TIMED_OUT else f"exit {code}"
    output = " ".join(lines[-TAIL_LINES:]).strip()
    msg = (
        f"Docker cannot start containers on this machine (`docker {args[0]}`: {detail}{': ' if output else ''}{output})"
        ". Restart Docker there (Docker Desktop on Windows and macOS). The runner holds the docker pools meanwhile, "
        "tries a container again every round, and takes runs again once one starts"
    )
    return ContainersFailError(msg)


async def check_containers(cwd: Path, caller: str) -> None:
    """
    Raise `ContainersFailError` unless a test container starts.

    `caller` names the container with this process, so two checks at once never share one. A check that timed out can
    leave its container behind: the next one of the same caller removes it first.
    """
    find = ["image", "ls", "--filter", f"label={LABEL_SANDBOX}=true", "--format", "{{.ID}}"]
    images = [line.strip() for line in await _ask(find, cwd, (0,)) if line.strip()]
    if not images:
        log.info("container_check_skipped", reason="no sandbox image yet")
        return
    name = f"fact-docker-check-{caller}-{os.getpid()}"
    await _ask(["rm", "--force", name], cwd)  # whatever it exits with: there may be none to remove
    options = ["--rm", "--pull", "never", "--network", "none", "--name", name, "--entrypoint", "/bin/sh"]
    for image in images:
        args = ["run", *options, image, "-c", "exit 0"]
        code, lines = await sandboxes.docker(args, cwd, CHECK_TIMEOUT_S)
        if code in STARTED:
            return
        if code != REFUSED or not any("No such image" in line for line in lines):
            raise _containers_fail(args, code, lines)
    log.info("container_check_skipped", reason="every sandbox image was removed during the check")
