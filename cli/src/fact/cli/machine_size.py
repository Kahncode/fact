"""What this machine can hold, for the slots `fact runner join` suggests, and its Docker."""

import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import psutil
from fact.core.machine_docker import DOCKER_INFO, MachineDocker, read_docker

GIB = 1024**3
MEMORY_PER_SLOT_GIB = 2
CHECK_TIMEOUT_S = 30
LINUX = sys.platform == "linux"  # tests set it


def _run(argv: Sequence[str]) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603 - an argument list, no shell
            list(argv), capture_output=True, text=True, timeout=CHECK_TIMEOUT_S, check=False
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    return done.stdout if done.returncode == 0 else None


RUN: Callable[[Sequence[str]], str | None] = _run  # a command's output, None when it fails; tests put a stand-in here


@dataclass(frozen=True)
class MachineSize:
    cpus: int
    memory_gib: int

    @property
    def suggested_slots(self) -> int:
        """One per CPU or per 2 GB of memory, whichever is fewer (`connecting-a-runner.md`, What `join` asks)."""
        return max(1, min(self.cpus, self.memory_gib // MEMORY_PER_SLOT_GIB))


def docker() -> MachineDocker | None:
    """Return how this machine's Docker runs; None when it does not answer."""
    return read_docker(RUN(DOCKER_INFO))


def docker_size() -> MachineSize | None:
    """Return what Docker may use (its virtual machine's on Windows and macOS); None when it does not answer."""
    found = docker()
    return None if found is None else MachineSize(found.cpus, round(found.memory_bytes / GIB))


def machine_size() -> MachineSize:
    return MachineSize(psutil.cpu_count() or 1, round(psutil.virtual_memory().total / GIB))


def has_git_lfs() -> bool:
    return RUN(["git", "lfs", "version"]) is not None
