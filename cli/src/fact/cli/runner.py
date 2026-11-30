"""
`fact runner` and `fact control`: run a runner, or the control worker, in the foreground, following the API's version.

A runner runs everything that touches a workspace for its pool's runs (`python -m fact.worker --role runner`), the
control worker the workflows and the control activities (`--role control`, what the `control-worker` image runs),
with this checkout's settings (`settings.api_url` and `temporal.address`) until Ctrl-C (`docs/spec/19-cloud.md`,
Control and runners). `fact dev` starts both itself, so in development you never type them.

Both follow the API's version (`fact.cli.api_follow`): each version is its own worker generation, run from its own pin
(`fact.cli.worker_pins`), the API's version newest and each older one with open runs until Temporal reports it
drained (`fact.cli.generations`); the control worker also stops the runs an older version keeps in a long wait, and
those past the drain limit, and starts their tasks again on the current one (`fact.cli.cloud_upgrade`).
`fact runner --no-follow` runs this checkout's runner instead, as one process. A
runner's slots (`--slots`) default to the pool's `max_concurrent_runs`, its machine id (`--machine-id`) to the host name.
"""

import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Annotated

import httpx
import typer
from fact.cli import drainage
from fact.cli.api_client import HTTP_TIMEOUT_S
from fact.cli.api_follow import ApiFollower, reader
from fact.cli.cloud_upgrade import CloudUpgrade
from fact.cli.console import emit
from fact.cli.dev_commands import worker_command
from fact.cli.dev_lock import LOCK_NAME, AlreadyRunningError, DevLock
from fact.cli.generations import Generations
from fact.cli.processes import ChildSpec, RunDir
from fact.cli.supervisor import INTERRUPTED, chain, run_all
from fact.cli.use import PinError, venv_python
from fact.cli.worker_pins import factory_repo, prepare_version
from fact.core.factory_sha import FACTORY_SHA_VAR
from fact.core.generations import Generation
from fact.core.local_auth import auth_headers
from fact.core.settings import Settings, get_settings


def runner(
    *,
    pool: Annotated[
        str | None, typer.Option(help="The runner pool to serve (default: every pool of the settings).")
    ] = None,
    slots: Annotated[
        int | None, typer.Option(min=1, help="Workspaces held at once (default: the pool's max_concurrent_runs).")
    ] = None,
    machine_id: Annotated[
        str | None, typer.Option(help="This machine's id in its queue `runner-<pool>-<id>` (default: the host name).")
    ] = None,
    follow: Annotated[
        bool, typer.Option(help="Run the API's version and each older one with open runs, each from its own pin.")
    ] = True,
) -> None:
    """Run a runner in the foreground against `settings.api_url` and Temporal, until Ctrl-C."""
    settings = get_settings()
    options: list[str] = []
    for flag, value in (("--pool", pool), ("--slots", slots), ("--machine-id", machine_id)):
        if value is not None:
            options += [flag, str(value)]
    typer.echo(f"fact runner: API {settings.api_url}, Temporal {settings.temporal.address} (Ctrl-C to stop)")
    if not follow:
        raise typer.Exit(run_until_drained([sys.executable, "-m", "fact.worker", "--role", "runner", *options]))
    raise typer.Exit(_exit_code(follow_api(settings, "runner", options)))


def control() -> None:
    """Run the control worker in the foreground, following the API's version, until Ctrl-C (the control-worker image)."""
    settings = get_settings()
    typer.echo(f"fact control: API {settings.api_url}, Temporal {settings.temporal.address} (Ctrl-C to stop)")
    raise typer.Exit(_exit_code(follow_api(settings, "control", [])))


def _exit_code(code: int) -> int:
    return 0 if code == INTERRUPTED else code


def follow_api(settings: Settings, role: str, options: list[str]) -> int:
    """Run `role`'s worker of each version that should run, following the API's version; return the exit code."""
    uv = shutil.which("uv")
    if uv is None:
        typer.echo("error: `uv` is not on PATH", err=True)
        return 1
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    lock = DevLock(settings.data_dir / LOCK_NAME)  # one supervisor per data folder, `fact dev` included
    try:
        lock.acquire()
    except AlreadyRunningError as exc:
        typer.echo(f"error: {exc}; give it a data folder of its own (`FACT_DATA_DIR`)", err=True)
        return 1
    try:
        return _supervise(settings, role, options, uv)
    finally:
        lock.release()


def _supervise(settings: Settings, role: str, options: list[str], uv: str) -> int:
    def log(line: str) -> None:
        emit("fact", len("fact"), line)

    def spec(checkout: Path, generation: Generation) -> list[ChildSpec]:
        child = worker_command(settings, role, checkout, generation)
        # a pin is its own factory SHA: the image's `FACT_FACTORY_SHA` names the image's, not the pin's
        return [replace(child, argv=[*child.argv, *options], unset=(*child.unset, FACTORY_SHA_VAR))]

    workers = Generations(
        settings,
        worker_spec=spec,
        api_spec=None,  # the API runs elsewhere, and leads
        in_use=lambda versions: drainage.versions_in_use(settings, versions),
        ready=lambda checkout: (checkout / "pyproject.toml").is_file() and venv_python(checkout).exists(),
        log=log,
    )
    try:
        repo = factory_repo(settings)
    except PinError as exc:
        typer.echo(f"error: {exc}", err=True)
        return 1
    prepare: Callable[[str], Path] = partial(prepare_version, settings, uv=uv, repo=repo)
    headers = auth_headers(settings)
    with httpx.Client(base_url=settings.api_url, headers=headers, timeout=HTTP_TIMEOUT_S) as http:
        follower = ApiFollower(
            settings, read=reader(http), prepare=prepare, workers=workers, runner=role == "runner", log=log
        )
        run_dir = RunDir(settings.data_dir / "run")
        try:
            specs = follower.start(run_dir)
        except KeyboardInterrupt:
            return INTERRUPTED
        except PinError as exc:
            typer.echo(f"error: {exc}", err=True)
            return 1
        restarters = [follower, workers]
        if role == "control":  # only the control worker stops and restarts the old versions' runs
            restarters.append(CloudUpgrade(settings, workers=workers, log=log))
        return run_all(specs, run_dir, chain(*restarters), workers.exited)


def run_until_drained(argv: list[str]) -> int:
    """
    Run the runner and wait for it to exit, however many Ctrl-Cs arrive; return its exit code.

    The runner gets each Ctrl-C too (the terminal sends it to the whole process group) and drains its workers, so a
    running agent step ends `AGENT_INTERRUPTED`; `subprocess.call` would kill it a moment after the first one.
    """
    child = subprocess.Popen(argv)  # noqa: S603 - this interpreter, fixed arguments
    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:
            continue  # the runner drains: keep waiting for it
