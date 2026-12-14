"""
Run git on the host, for the factory's own checkouts (`loader.py`, `home_git`, `bases`), never for a run's clone.

A run's clone is pushed through `Runner.exec` instead (`fact.worker.git_push`).
"""

from collections.abc import Callable, Mapping
from pathlib import Path

from fact.worker.runners.base import ExecExit, ExecLine
from fact.worker.runners.process import build_env, spawn, stream

GIT_TIMEOUT = 600.0
# Git for Windows opens no path over 260 characters (MAX_PATH) unless `core.longpaths` is on, and a pinned clone's own
# files (`.git/objects/pack/pack-<hash>.idx`) take 68 of them past the clone's folder: under a deep data dir it then
# cannot read its own packs and finds no commit at all. Other platforms ignore the key.
LONG_PATHS = ("-c", "core.longpaths=true")


async def run_git(
    args: list[str], cwd: Path, env: Mapping[str, str] | None = None, redact: Callable[[str], str] = str
) -> tuple[int, list[str]]:
    """
    Run `git <args>` and return its exit code and its merged output lines, each passed through `redact`.

    It runs with `core.longpaths` on (`LONG_PATHS`), so a checkout under a deep data dir loads on Windows.
    """
    proc = await spawn(["git", *LONG_PATHS, *args], cwd, build_env({"GIT_TERMINAL_PROMPT": "0", **(env or {})}))
    lines: list[str] = []
    code = -1
    async for item in stream(proc, GIT_TIMEOUT):
        if isinstance(item, ExecLine):
            lines.append(redact(item.text))
        elif isinstance(item, ExecExit):
            code = item.exit_code
    return code, lines
