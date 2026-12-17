"""
Which of a workflow's `sandbox_args` the runner refuses: those that weaken the isolation (`docs/spec/sandboxes.md`).

A workflow's arguments go to `docker run` last, after fact's hardening and the runner's `run_args`, so one of them
overrides both. `refused_sandbox_args` reads them as Docker's own flag parser does (pflag): `--flag value`,
`--flag=value`, a short flag with its value joined (`-v/host:/x`, `-v=/host:/x`) or after a cluster of booleans
(`-itv /host:/x`), and the aliases (`--net` for `--network`). It refuses what gives more rights, reaches the host's
files, joins the host's or another container's namespaces, publishes a port, raises a limit above the runner's own, or
sets what fact manages (the container's name, labels, entrypoint and image).

Anything it cannot parse is refused too: an unknown flag, a flag missing its value, a value that is no size or number,
and an argument that is no option, which Docker would take for the image (`--` included).

A list of refusals rather than of permitted arguments, so a project tunes its container freely (`--env`, `--shm-size`,
`--tmpfs`, `--ulimit`); a new dangerous Docker option passes until it is added to `_REFUSED`. Every `docker run` option
is in `_VALUE_FLAGS` or `_BOOL_FLAGS` so the parser knows which take a value.
"""

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

RIGHTS = "more rights"
HOST_FILES = "the host's files"
NAMESPACES = "the host's or another container's namespaces"
PORTS = "ports published on the host"
FACT_OWN = "set by fact to manage the container"
UNPARSED = "cannot be parsed"
IMAGE = "no option: Docker would take it for the image"
ABOVE = "above the runner's limit"

# each `docker run` option the runner refuses, by its long name, and why
_REFUSED: dict[str, str] = {
    **dict.fromkeys(
        (
            "privileged", "cap-add", "security-opt", "device", "device-cgroup-rule", "device-read-bps",
            "device-read-iops", "device-write-bps", "device-write-iops", "gpus", "user", "group-add", "runtime",
        ),
        RIGHTS,
    ),
    **dict.fromkeys(
        ("volume", "mount", "volumes-from", "env-file", "label-file", "cidfile", "use-api-socket"), HOST_FILES
    ),
    **dict.fromkeys(("network", "pid", "ipc", "uts", "userns", "cgroupns", "cgroup-parent"), NAMESPACES),
    **dict.fromkeys(("publish", "publish-all"), PORTS),
    **dict.fromkeys(("name", "label", "entrypoint"), FACT_OWN),
}  # fmt: skip
LIMITS = ("memory", "cpus", "pids-limit")  # refused above the runner's own, or unlimited

# `docker run`'s options taking a value, then its boolean ones, by their long names
_VALUE_FLAGS = frozenset(
    {
        "add-host", "annotation", "attach", "blkio-weight", "blkio-weight-device", "cap-add", "cap-drop",
        "cgroup-parent", "cgroupns", "cidfile", "cpu-count", "cpu-percent", "cpu-period", "cpu-quota",
        "cpu-rt-period", "cpu-rt-runtime", "cpu-shares", "cpus", "cpuset-cpus", "cpuset-mems", "detach-keys",
        "device", "device-cgroup-rule", "device-read-bps", "device-read-iops", "device-write-bps",
        "device-write-iops", "dns", "dns-option", "dns-search", "domainname", "entrypoint", "env", "env-file",
        "expose", "gpus", "group-add", "health-cmd", "health-interval", "health-retries", "health-start-interval",
        "health-start-period", "health-timeout", "hostname", "io-maxbandwidth", "io-maxiops", "ip", "ip6", "ipc",
        "isolation", "kernel-memory", "label", "label-file", "link", "link-local-ip", "log-driver", "log-opt",
        "mac-address", "memory", "memory-reservation", "memory-swap", "memory-swappiness", "mount", "name",
        "network", "network-alias", "oom-score-adj", "pid", "pids-limit", "platform", "publish", "pull", "restart",
        "runtime", "security-opt", "shm-size", "stop-signal", "stop-timeout", "storage-opt", "sysctl", "tmpfs",
        "ulimit", "user", "userns", "uts", "volume", "volume-driver", "volumes-from", "workdir",
    }
)  # fmt: skip
_BOOL_FLAGS = frozenset(
    {
        "detach", "disable-content-trust", "help", "init", "interactive", "no-healthcheck", "oom-kill-disable",
        "privileged", "publish-all", "quiet", "read-only", "rm", "sig-proxy", "tty", "use-api-socket",
    }
)  # fmt: skip
_ALIASES = {"net": "network", "net-alias": "network-alias"}
_SHORT = {
    "a": "attach", "c": "cpu-shares", "d": "detach", "e": "env", "h": "hostname", "i": "interactive", "l": "label",
    "m": "memory", "p": "publish", "P": "publish-all", "q": "quiet", "t": "tty", "u": "user", "v": "volume",
    "w": "workdir",
}  # fmt: skip
_SIZE = re.compile(r"^([0-9]+(?:\.[0-9]+)?)\s*([kmgtp]?)(?:i?b)?$", re.IGNORECASE)  # Docker's `RAMInBytes`
_UNITS = {"": 1, "k": 1 << 10, "m": 1 << 20, "g": 1 << 30, "t": 1 << 40, "p": 1 << 50}


@dataclass(frozen=True)
class SandboxLimits:
    """The runner's own limits of a run's container (`RunnerPool.memory`, `cpus`, `pids`)."""

    memory: str
    cpus: float
    pids: int


@dataclass(frozen=True)
class RefusedArg:
    """One refused argument, as the workflow wrote it (a flag and its separate value joined by a space), and why."""

    argument: str
    reason: str

    def __str__(self) -> str:
        """Render it as `<argument> (<reason>)`."""
        return f"{self.argument} ({self.reason})"


@dataclass(frozen=True)
class _Option:
    name: str | None  # the long name; None when it is unknown or malformed
    value: str | None
    written: str  # as the workflow wrote it


def refused_sandbox_args(args: Sequence[str], limits: SandboxLimits | None) -> list[RefusedArg]:
    """
    Return every argument of `args` the runner refuses, in order; none when all pass.

    `limits` None (the project check, which knows no runner) checks only that a limit is a well-formed, bounded value.
    """
    refused: list[RefusedArg] = []
    for option in _options(args):
        if option.name is None:
            refused.append(RefusedArg(option.written, IMAGE if not option.written.startswith("-") else UNPARSED))
        elif option.name in _REFUSED:
            refused.append(RefusedArg(option.written, _REFUSED[option.name]))
        elif option.name in LIMITS and (reason := _limit_reason(option.name, option.value or "", limits)):
            refused.append(RefusedArg(option.written, reason))
    return refused


def _options(args: Sequence[str]) -> list[_Option]:
    """Split `args` into options as Docker's parser does; an unknown or malformed one has no name."""
    options: list[_Option] = []
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg.startswith("--") and arg != "--":
            name, eq, value = arg[2:].partition("=")
            name = _ALIASES.get(name, name)
            if name in _VALUE_FLAGS and not eq:
                if i >= len(args):
                    options.append(_Option(None, None, arg))
                    continue
                value, arg = args[i], f"{arg} {args[i]}"
                i += 1
            known = name in _VALUE_FLAGS or name in _BOOL_FLAGS
            options.append(_Option(name if known else None, value, arg))
        elif arg.startswith("-") and len(arg) > 1:
            cluster, taken = _short_cluster(arg, args[i] if i < len(args) else None)
            options += cluster
            i += taken
        else:  # no option (`--` and `-` too): Docker would take it for the image
            options.append(_Option(None, None, arg))
    return options


def _short_cluster(arg: str, following: str | None) -> tuple[list[_Option], int]:
    """Read `-abc`: booleans, then at most one flag taking the rest (or `following`) as its value; args consumed."""
    options: list[_Option] = []
    chars = arg[1:]
    for index, char in enumerate(chars):
        name = _SHORT.get(char)
        rest = chars[index + 1 :]
        if name is None:
            return [_Option(None, None, arg)], 0
        if name in _BOOL_FLAGS:
            options.append(_Option(name, None, arg))
            if rest.startswith("="):  # `-i=true`: the value ends the cluster
                return options, 0
            continue
        if rest:
            return [*options, _Option(name, rest.removeprefix("="), arg)], 0
        if following is None:
            return [_Option(None, None, arg)], 0
        return [*options, _Option(name, following, f"{arg} {following}")], 1
    return options, 0


def _limit_reason(name: str, value: str, limits: SandboxLimits | None) -> str | None:
    """Why a limit's value is refused: unparsed, unlimited, or above the runner's own; None when it passes."""
    if name == "memory":
        wanted, cap = _bytes(value), _bytes(limits.memory) if limits else None
    elif name == "cpus":
        wanted, cap = _number(value, float), float(limits.cpus) if limits else None
    else:
        wanted, cap = _number(value, int), float(limits.pids) if limits else None
    if wanted is None or math.isnan(wanted):
        return UNPARSED
    if wanted <= 0:
        return f"{ABOVE}: unlimited"
    if cap is not None and wanted > cap:
        return ABOVE
    return None


def _bytes(value: str) -> float | None:
    match = _SIZE.match(value.strip())
    return float(match[1]) * _UNITS[match[2].lower()] if match else None


def _number(value: str, parse: type[float | int]) -> float | None:
    try:
        return float(parse(value))
    except ValueError:
        return None
