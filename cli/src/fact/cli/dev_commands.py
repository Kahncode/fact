"""
The factory's processes `fact dev` runs: Temporal, the API, the foreman and the runner, each a `ChildSpec`.

One runner per generation (or for the source tree). The UI's Vite dev server is not one of them (`fact.cli.web_dev`).

Every factory process starts without the venv activation `fact dev` may have inherited, so the workspaces they create
see a plain environment.
"""

import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

import typer
from fact.cli.processes import SOURCE_BUILD, ChildSpec
from fact.cli.use import venv_python
from fact.core.generations import RUNNER_ROLE, WORKER_PREFIX, Generation, worker_name
from fact.core.runner_auth import FACTORY_SECRET_VARS
from fact.core.settings import Settings

TEMPORAL_UI_PORT = 8233
IS_WINDOWS = sys.platform == "win32"
# what activating a venv sets; children get neither, so workspaces never see an activation from VS Code or `uv run`
VENV_VARS = ("VIRTUAL_ENV", "VIRTUAL_ENV_PROMPT")
type Prepare = Callable[[], dict[str, str] | None]  # a child's variables at each start (`ChildSpec.prepare`)


def temporal_endpoint(settings: Settings) -> tuple[str, int]:
    """Split `temporal.address` (`host:port`, IPv6 hosts in brackets) for the port check."""
    address = settings.temporal.address
    host, _, port = address.rpartition(":")
    if not port.isdigit():
        msg = f"temporal.address must be host:port, got {address!r}"
        raise typer.BadParameter(msg)
    return host.strip("[]") or "localhost", int(port)


def python_argv(pinned: Path | None) -> list[str]:
    """Return the Python to run: this interpreter, or the pinned checkout's venv Python (no `uv run` activation)."""
    return [sys.executable] if pinned is None else [str(venv_python(pinned))]


def deactivated_path(environ: Mapping[str, str]) -> str | None:
    """Return `PATH` without the active venv's scripts folder, or None when no venv is active."""
    venv = environ.get("VIRTUAL_ENV")
    if not venv:
        return None
    scripts = Path(venv) / ("Scripts" if IS_WINDOWS else "bin")
    return os.pathsep.join(p for p in environ.get("PATH", "").split(os.pathsep) if p and Path(p) != scripts)


def _child_env(environ: Mapping[str, str] | None) -> dict[str, str]:
    env: dict[str, str] = {}
    path = deactivated_path(os.environ if environ is None else environ)
    if path is not None:
        env["PATH"] = path
    return env


def api_command(settings: Settings, pinned: Path | None = None, environ: Mapping[str, str] | None = None) -> ChildSpec:
    """
    Return the API process: from the source tree, or from `pinned`'s venv, reading its own `fact.yaml` and `.env`.

    Every factory process starts without the venv activation `fact dev` may have inherited, so the workspaces they
    create see a plain environment.
    """
    build = SOURCE_BUILD if pinned is None else pinned.name
    argv = [*python_argv(pinned), "-m", "fact.api"]
    return ChildSpec("api", argv, build=build, port=settings.api.port, env=_child_env(environ), unset=VENV_VARS)


def foreman_command(
    settings: Settings, pinned: Path | None = None, environ: Mapping[str, str] | None = None
) -> ChildSpec:
    """
    Return the foreman (`python -m fact.api.foreman`), from the same build as the API.

    A pass over each project every `foreman.dev_interval_seconds` with a time box of `foreman.dev_max_seconds`, and
    at once over one that goes live. It starts once the API accepts connections (the API migrates the database),
    and stops on its stop file. A `sync` an older `fact dev` recorded is the same service under its former name: it is
    stopped, never left running beside this one.
    """
    foreman = settings.foreman
    argv = [*python_argv(pinned), "-m", "fact.api.foreman"]
    argv += ["--interval-seconds", str(foreman.dev_interval_seconds), "--max-seconds", str(foreman.dev_max_seconds)]
    build, api = SOURCE_BUILD if pinned is None else pinned.name, (settings.api.host, settings.api.port)
    env = _child_env(environ)
    return ChildSpec("foreman", argv, build=build, wait_for=api, env=env, unset=VENV_VARS, replaces="sync")


def worker_command(
    settings: Settings,
    pinned: Path | None = None,
    generation: Generation | None = None,
    environ: Mapping[str, str] | None = None,
    *,
    prepare: Prepare | None = None,
) -> ChildSpec:
    """
    Return the runner's process, waiting for Temporal's port: the source tree's, or a generation's from its pin.

    The runner hosts its projects' workflow code, so it starts without the factory's own secrets in its environment
    (`fact.core.runner_auth.FACTORY_SECRET_VARS`), which it refuses to start with. `prepare`: what gives it more
    variables at each start (`fact dev`'s runner its pools and tokens).
    """
    argv = [*python_argv(pinned), "-m", "fact.worker", "--role", RUNNER_ROLE]
    name, build = f"{WORKER_PREFIX}{RUNNER_ROLE}", SOURCE_BUILD if pinned is None else pinned.name
    if generation is not None:
        argv += ["--generation", generation.id]
        name = worker_name(generation)
    wait_for = temporal_endpoint(settings)
    unset = (*VENV_VARS, *FACTORY_SECRET_VARS)
    env = _child_env(environ)
    return ChildSpec(name, argv, build=build, wait_for=wait_for, env=env, unset=unset, prepare=prepare)


def temporal_argv(temporal_exe: str, db: Path, port: int) -> list[str]:
    """Return the command of a local Temporal server on the database file `db`."""
    return [temporal_exe, "server", "start-dev", "--db-filename", str(db), "--port", str(port)]


def build_commands(  # noqa: PLR0913 - the processes and what they start with
    settings: Settings,
    temporal_exe: str,
    pinned: Path | None = None,
    environ: Mapping[str, str] | None = None,
    workers: list[ChildSpec] | None = None,
    *,
    prepare_runner: Prepare | None = None,
) -> list[ChildSpec]:
    """Return the processes `fact dev` starts, in order: Temporal, the API, the foreman, `workers` (the source's runner)."""
    _, temporal_port = temporal_endpoint(settings)
    temporal = temporal_argv(temporal_exe, settings.temporal_db_path, temporal_port)
    temporal += ["--ui-port", str(TEMPORAL_UI_PORT)]
    api = api_command(settings, pinned, environ)
    workers = [worker_command(settings, environ=environ, prepare=prepare_runner)] if workers is None else workers
    # killed, not stopped gracefully: it has no stop file to watch
    temporal_spec = ChildSpec("temporal", temporal, build=api.build, port=temporal_port, graceful=False)
    return [temporal_spec, api, foreman_command(settings, pinned, environ), *workers]


def plain_env(environ: Mapping[str, str]) -> dict[str, str]:
    """Return `environ` without a venv activation, for the `fact dev` a launcher runs from a pin."""
    env = {k: v for k, v in environ.items() if k not in VENV_VARS}
    if (path := deactivated_path(environ)) is not None:
        env["PATH"] = path
    return env
