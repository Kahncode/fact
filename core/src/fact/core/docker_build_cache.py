"""
Which `docker` commands prune a runner's build cache, and what they say they freed (`docs/spec/operations.md`).

Docker's build cache names no owner, so it is pruned only where the daemon is fact's alone: rootless Docker
(`fact.core.machine_docker`), never Docker Desktop or a system daemon. Two prunes, as one with both limits would keep an
old record while the cache is small: what went unused for `UNUSED_FOR`, then the oldest beyond `MAX_BYTES`. The runner runs
them after an image build (`fact.worker.build_cache`) and in its cleanup passes (`fact.cli.build_cache`).
"""

import re

from fact.core.machine_docker import DOCKER_INFO, DockerMode, read_docker

UNUSED_FOR = "168h"  # a week: the weekly build ignores the cache, so an older record is never used again
MAX_BYTES = 20_000_000_000
INFO = DOCKER_INFO[1:]
PRUNE = ("builder", "prune")
PRUNE_HELP = (*PRUNE, "--help")
SIZE_FLAGS = ("--max-used-space", "--keep-storage")  # the installed Docker's: the second before buildx 0.17
_TOTAL = re.compile(r"^Total(?: reclaimed space)?:\s*(\S+)\s*$", re.MULTILINE)


def may_prune(info: str) -> bool:
    """Whether the daemon `docker info` (`INFO`) describes is fact's alone: rootless."""
    docker = read_docker(info)
    return docker is not None and docker.mode is DockerMode.ROOTLESS


def prune_commands(help_text: str) -> list[tuple[str, ...]]:
    """Return the `docker` arguments of each prune, with the size flag the installed Docker's help (`PRUNE_HELP`) names."""
    commands = [(*PRUNE, "--force", "--filter", f"until={UNUSED_FOR}")]
    size = next((flag for flag in SIZE_FLAGS if flag in help_text), None)
    if size is not None:
        commands.append((*PRUNE, "--force", size, str(MAX_BYTES)))
    return commands


def freed(output: str) -> str:
    """Return the space a prune says it freed (`1.2GB`); "" when none."""
    totals = _TOTAL.findall(output)
    return totals[-1] if totals and totals[-1] != "0B" else ""
