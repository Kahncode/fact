"""
What the runner's own Docker commands say of its Docker: one that hung, or that Docker itself failed.

`docker info` can answer while no container starts (a stuck kernel, a daemon answering 500), so a command of real work
is what notices it. `docker_cli.docker` notes such a command in `FAILURES`; `docker_watch.DockerWatch`, which it
wakes, then starts one test container and holds the runner's `docker` pools only if that fails too. A failure noted is
a suspicion, never a verdict: one refused argument or one slow command costs a container, nothing else.

It lives in the process: a restart loses it, and the runner tries a container at its start anyway.
"""

import re
from collections.abc import Sequence

from fact.worker.wake import Wake

HUNG_S = 60.0  # a command still running then is noted, whether or not it is given longer
RUN_REFUSED = 125  # `docker run`'s exit code when Docker, not the container's command, failed
# what the CLI prints when the daemon fails or is out of reach, never when it refuses a request (a name in use, no
# such container: "Error response from daemon")
_DAEMON_FAILED = re.compile(
    r"request returned 5\d\d\b|cannot connect to the docker daemon|failed to connect to the docker api|"
    r"error during connect",
    re.IGNORECASE,
)


def daemon_failed(lines: Sequence[str]) -> bool:
    """Whether the CLI's output says Docker itself failed, not what it was asked."""
    return any(_DAEMON_FAILED.search(line) for line in lines)


def refused_by_docker(args: Sequence[str], code: int, lines: Sequence[str]) -> bool:
    """Whether `docker <args>`, which exited `code`, failed for a reason that may be Docker's."""
    return code != 0 and (daemon_failed(lines) or (args[0] == "run" and code == RUN_REFUSED))


class DockerFailures:
    """The last command that may have failed for Docker's sake, until the watch takes it."""

    def __init__(self) -> None:
        self._last: str | None = None
        self.woken = Wake()  # set: the watch checks Docker now

    def note(self, args: Sequence[str], why: str) -> None:
        """Have the watch check that Docker still starts containers."""
        self._last = f"docker {' '.join(args[:2])}: {why}"
        self.woken.set()

    def take(self) -> str | None:
        """Return the command noted since the last call, if any."""
        last, self._last = self._last, None
        return last


FAILURES = DockerFailures()
