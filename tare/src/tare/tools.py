"""
The measuring tools tare runs as programs: scc (line counts) and jscpd (duplication).

They are installed ahead, never by tare: a missing one fails `tare collect` naming its install command. The Python
libraries (lizard here, each plugin's own through its `versions()`) are tare's own dependencies.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from importlib.metadata import version
from pathlib import Path

from tare import gitutil, plugins

INSTALL = {
    "scc": "a release of https://github.com/boyter/scc/releases on PATH",
    "jscpd": "`npm install -g jscpd`",
}
LIBRARIES = ("lizard",)
VERSION = re.compile(r"\d+(?:\.\d+)+")


class ToolError(RuntimeError):
    pass


def program(name: str) -> str:
    """The path of a measuring tool on PATH; `ToolError` naming how to install it when it is missing."""
    found = shutil.which(name)
    if found is None:
        msg = f"{name} is not on PATH: install {INSTALL[name]}"
        raise ToolError(msg)
    return found


def missing() -> list[str]:
    return [name for name in INSTALL if shutil.which(name) is None]


def run(name: str, *argv: str, cwd: Path) -> str:
    done = subprocess.run(
        [program(name), *argv],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        msg = f"{name} {' '.join(argv)} exited with {done.returncode}: {done.stderr.strip()[-2000:]}"
        raise ToolError(msg)
    return done.stdout


def _program_version(name: str) -> str:
    match = VERSION.search(run(name, "--version", cwd=Path.cwd()))
    return match.group(0) if match else "unknown"


def versions() -> dict[str, str]:
    """Every tool's version, recorded in each snapshot: the programs, the core libraries, every plugin's and git."""
    found = {name: _program_version(name) for name in INSTALL}
    found |= {name: version(name) for name in LIBRARIES}
    for plugin in plugins.PLUGINS:
        found |= plugin.versions()
    found["git"] = gitutil.version()
    return dict(sorted(found.items()))
