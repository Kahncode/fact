"""
The UI's Vite dev server: the developer's workbench, run by the `fact dev` a person starts, from that repository's `web/`.

It is not one of the factory's processes: it is not recorded in `<data_dir>/run/`, adopted or stopped by
`fact shutdown`, and lives exactly as long as the `fact dev` that started it, whichever pin the factory runs
from (that one serves its own built UI on the API's port). On Windows a kill-on-close job object
(`fact.cli.job_object`) ends it however that `fact dev` ends; on POSIX it stays in the terminal's process group (Ctrl-C
and a closed terminal reach it) and writes to a pipe that breaks with `fact dev`. A normal exit kills its tree.
"""

import contextlib
import os
import subprocess
import sys
import threading
from collections.abc import Generator, Mapping
from pathlib import Path
from typing import IO

import psutil
import typer
from fact.cli.console import emit
from fact.cli.dev_commands import plain_env
from fact.cli.log_colors import use_colors
from fact.cli.processes import kill_tree
from fact.cli.supervisor import port_open
from fact.cli.use import PNPM_MISSING, PinError, find_pnpm, install_web
from fact.core.settings import Settings

IS_WINDOWS = sys.platform == "win32"
UI_PORT = 5173  # Vite's own default; `--strictPort` makes a taken port an error rather than another URL
NAME = "web"
WIDTH = len("fact")
PUMP_JOIN_S = 2.0


def ui_url() -> str:
    return f"http://localhost:{UI_PORT}"


def vite_argv(pnpm: str) -> list[str]:
    """Run in web/: corepack picks pnpm's version from the `package.json` nearest the working directory, not `--dir`."""
    return [pnpm, "dev", "--port", str(UI_PORT), "--strictPort"]


def vite_env(settings: Settings, environ: Mapping[str, str]) -> dict[str, str]:
    """
    `environ` without a venv activation, with `FACT_API_URL`, the API Vite proxies `/api` to.

    Vite writes to a pipe, so it is told to colour its output when `fact dev`'s own goes to a terminal.
    """
    colors = {"FORCE_COLOR": "1"} if use_colors(environ=environ) else {}
    return {**plain_env(environ), **colors, "FACT_API_URL": settings.api_url}


def installed_or_exit(web: Path) -> str:
    """Install `web`'s packages from its lockfile and return pnpm; exit saying why when pnpm is missing or fails."""
    try:
        pnpm = find_pnpm()
    except PinError as exc:
        typer.echo(f"error: {PNPM_MISSING}", err=True)
        raise typer.Exit(1) from exc
    try:
        install_web(web, pnpm)
    except PinError as exc:
        typer.echo(f"error: the UI's packages could not be installed: {exc}", err=True)
        raise typer.Exit(1) from exc
    return pnpm


def _pump(out: IO[bytes], popen: subprocess.Popen[bytes], stopping: threading.Event) -> None:
    for line in out:
        emit(NAME, WIDTH, line.decode("utf-8", "replace"))
    if not stopping.is_set():
        emit(NAME, WIDTH, f"the UI dev server exited with code {popen.wait()}")


def _popen(argv: list[str], env: dict[str, str], cwd: Path | None) -> subprocess.Popen[bytes]:
    # Windows: its own hidden console, so Ctrl-C does not reach `pnpm.cmd` (which would ask to end the batch job)
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0
    return subprocess.Popen(  # noqa: S603
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=flags,
    )


def _bind_to_us(pid: int) -> contextlib.AbstractContextManager[object]:
    if not IS_WINDOWS:
        return contextlib.nullcontext()
    from fact.cli.job_object import KillOnClose  # noqa: PLC0415 (Windows only)

    try:
        return contextlib.closing(KillOnClose(pid))
    except OSError as exc:
        emit(NAME, WIDTH, f"warning: the UI dev server may outlive fact dev if it is killed ({exc})")
        return contextlib.nullcontext()


@contextlib.contextmanager
def attached(argv: list[str], env: dict[str, str], cwd: Path | None = None) -> Generator[subprocess.Popen[bytes]]:
    """Run `argv` in `cwd` for the duration of the block, its output printed as `web`; it never outlives this process."""
    popen = _popen(argv, env, cwd)
    stopping = threading.Event()
    assert popen.stdout is not None  # noqa: S101 (stdout=PIPE)
    pump = threading.Thread(target=_pump, args=(popen.stdout, popen, stopping), name="tail-web", daemon=True)
    with _bind_to_us(popen.pid):
        pump.start()
        try:
            yield popen
        finally:
            stopping.set()
            with contextlib.suppress(psutil.Error):
                kill_tree(psutil.Process(popen.pid))
            popen.wait()
            pump.join(timeout=PUMP_JOIN_S)


@contextlib.contextmanager
def ui_dev_server(settings: Settings, source: Path) -> Generator[None]:
    """Run `source`'s Vite dev server for the duration of the block, its packages installed first."""
    web = source / "web"
    pnpm = installed_or_exit(web)
    if port_open("localhost", UI_PORT):
        emit(NAME, WIDTH, f"port {UI_PORT} is taken (a Vite dev server left running?): not starting the UI dev server")
        yield
        return
    with attached(vite_argv(pnpm), vite_env(settings, os.environ), web):
        emit(NAME, WIDTH, f"UI dev server (this repository's web/): {ui_url()}")
        yield
