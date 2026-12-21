"""
The factory's processes `fact dev` runs: Temporal, the API, the task sync service and the workers, each a `ChildSpec`.

The workers are a control worker and a runner per generation (or for the source tree). The UI's Vite dev server is not one of them (`fact.cli.web_dev`).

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
from fact.core.generations import WORKER_ROLES, Generation, single_worker_name, worker_name
from fact.core.runner_auth import FACTORY_SECRET_VARS
from fact.core.settings import Settings

TEMPORAL_UI_PORT = 8233
IS_WINDOWS = sys.platform == "win32"
RUNNER_ROLE = Path("worker") / "src" / "fact" / "worker" / "runner_role.py"  # in a pin that runs the two roles
# what activating a venv sets; children get neither, so workspaces never see an activation from VS Code or `uv run`
VENV_VARS = ("VIRTUAL_ENV", "VIRTUAL_ENV_PROMPT")
RUNNER = "runner"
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


def sync_command(settings: Settings, pinned: Path | None = None, environ: Mapping[str, str] | None = None) -> ChildSpec:
    """
    Return the task sync service (`python -m fact.api.sync`), from the same build as the API.

    A full pass every `task_sync.dev_interval_seconds` with a time box of `task_sync.dev_max_seconds`, and the first
    sync of each project that goes live. It starts once the API accepts connections (the API migrates the database),
    and stops on its stop file.
    """
    task_sync = settings.task_sync
    argv = [*python_argv(pinned), "-m", "fact.api.sync"]
    argv += ["--interval-seconds", str(task_sync.dev_interval_seconds), "--max-seconds", str(task_sync.dev_max_seconds)]
    build, api = SOURCE_BUILD if pinned is None else pinned.name, (settings.api.host, settings.api.port)
    return ChildSpec("sync", argv, build=build, wait_for=api, env=_child_env(environ), unset=VENV_VARS)


def worker_command(  # noqa: PLR0913 - the worker, its build and what it starts with
    settings: Settings,
    role: str,
    pinned: Path | None = None,
    generation: Generation | None = None,
    environ: Mapping[str, str] | None = None,
    *,
    prepare: Prepare | None = None,
) -> ChildSpec:
    """
    Return a worker process of `role`, waiting for Temporal's port: the source tree's, or a generation's from its pin.

    The runner hosts its projects' workflow code, so it starts without the factory's own secrets in its environment
    (`fact.core.runner_auth.FACTORY_SECRET_VARS`), which it refuses to start with. `prepare`: what gives it more
    variables at each start (`fact dev`'s runner its pool tokens).
    """
    argv = [*python_argv(pinned), "-m", "fact.worker", "--role", role]
    name, build = f"worker-{role}", SOURCE_BUILD if pinned is None else pinned.name
    if generation is not None:
        argv += ["--generation", generation.id]
        name = worker_name(generation, role)
    wait_for = temporal_endpoint(settings)
    unset = (*VENV_VARS, *FACTORY_SECRET_VARS) if role == RUNNER else VENV_VARS
    env = _child_env(environ)
    return ChildSpec(name, argv, build=build, wait_for=wait_for, env=env, unset=unset, prepare=prepare)


def worker_commands(
    settings: Settings,
    pinned: Path | None = None,
    generation: Generation | None = None,
    environ: Mapping[str, str] | None = None,
    *,
    prepare_runner: Prepare | None = None,
) -> list[ChildSpec]:
    """
    Return a generation's worker processes (or the source tree's): its control worker, then its runner.

    `prepare_runner`: what gives the runner its pools and tokens at each start (`fact dev`'s, `dev_pool_tokens`).

    A pin from before the split runs one worker, `worker-<id>`, as it did: an older generation draining its runs.
    """
    if pinned is not None and generation is not None and not (pinned / RUNNER_ROLE).exists():
        argv = [*python_argv(pinned), "-m", "fact.worker", "--generation", generation.id]
        env, wait_for = _child_env(environ), temporal_endpoint(settings)
        name = single_worker_name(generation)
        return [ChildSpec(name, argv, build=pinned.name, wait_for=wait_for, env=env, unset=VENV_VARS)]
    return [
        worker_command(
            settings, role, pinned, generation, environ, prepare=prepare_runner if role == "runner" else None
        )
        for role in WORKER_ROLES
    ]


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
    """Return the processes `fact dev` starts, in order: Temporal, the API, the task sync, `workers` (the source's two)."""
    _, temporal_port = temporal_endpoint(settings)
    temporal = temporal_argv(temporal_exe, settings.temporal_db_path, temporal_port)
    temporal += ["--ui-port", str(TEMPORAL_UI_PORT)]
    api = api_command(settings, pinned, environ)
    workers = worker_commands(settings, environ=environ, prepare_runner=prepare_runner) if workers is None else workers
    # killed, not stopped gracefully: it has no stop file to watch
    temporal_spec = ChildSpec("temporal", temporal, build=api.build, port=temporal_port, graceful=False)
    return [temporal_spec, api, sync_command(settings, pinned, environ), *workers]


def plain_env(environ: Mapping[str, str]) -> dict[str, str]:
    """Return `environ` without a venv activation, for the `fact dev` a launcher runs from a pin."""
    env = {k: v for k, v in environ.items() if k not in VENV_VARS}
    if (path := deactivated_path(environ)) is not None:
        env["PATH"] = path
    return env
