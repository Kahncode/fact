"""
Follow the API's version: run a runner's, or the control worker's, worker of each version that should run.

Each version is its own worker generation, the API's version newest and each older one with open runs until Temporal
reports it drained (`fact.cli.generations`); the control worker also stops the runs an older version keeps in a long
wait, and those past the drain limit, and starts their tasks again on the current one (`fact.cli.cloud_upgrade`). An
installed runner runs each version from a venv of its own (`fact.cli.version_venvs`), a checkout each from a pin of it
(`fact.cli.worker_pins`).
"""

import shutil
import sys
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path

import httpx
import typer
from fact.cli import drainage, leftovers, version_venvs
from fact.cli.api_client import HTTP_TIMEOUT_S
from fact.cli.api_follow import ApiFollower, reader
from fact.cli.cloud_upgrade import CloudUpgrade
from fact.cli.console import emit
from fact.cli.dev_commands import worker_command
from fact.cli.dev_lock import CONTROL, LOCK_NAME, RUNNER, AlreadyRunningError, DevLock
from fact.cli.drained_cleanup import DrainedCleanup
from fact.cli.generations import Generations
from fact.cli.processes import ChildSpec, RunDir
from fact.cli.public_temporal import read_public, resolved, temporal_env
from fact.cli.relaunch import SelfRestart
from fact.cli.runner_home import Home
from fact.cli.runner_home_status import status_lines
from fact.cli.supervisor import INTERRUPTED, Restarter, chain, run_all
from fact.cli.use import PinError, venv_python
from fact.cli.worker_pins import factory_repo, prepare_version
from fact.core.factory_sha import FACTORY_SHA_VAR, factory_sha
from fact.core.generations import Generation
from fact.core.local_auth import auth_headers
from fact.core.runner_auth import runner_env, runner_headers
from fact.core.settings import CONFIG_VAR, REPO_ROOT, Settings, config_file, reads_runner_home


def launched_env(settings: Settings) -> dict[str, str]:
    """Return what a process run from a version's venv needs to read this runner's settings, API and credential."""
    return {**runner_env(settings), CONFIG_VAR: str(config_file().resolve())}


def follow_api(  # noqa: PLR0913
    settings: Settings,
    role: str,
    options: list[str],
    *,
    machine_id: str | None = None,
    launcher: int | None = None,
    in_version: bool = False,
) -> int:
    """
    Run `role`'s worker of each version that should run, following the API's version; return the exit code.

    `in_version`: this runner runs from a version's venv, started by `launcher`, and exits with `RESTART` once
    another version is current.
    """
    uv = shutil.which("uv")
    if uv is None:
        typer.echo("error: `uv` is not on PATH", err=True)
        return 1
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    lock = DevLock(
        settings.data_dir / LOCK_NAME, RUNNER if role == "runner" else CONTROL
    )  # one supervisor per data folder, `fact dev` included
    try:
        lock.acquire()
    except AlreadyRunningError as exc:
        return already_running(exc, settings)
    try:
        if role == "runner" and (in_version or not runs_from_checkout()):
            settings = _with_public_temporal(settings, machine_id)
        return _supervise(settings, role, options, uv, machine_id, launcher=launcher, in_version=in_version)
    except KeyboardInterrupt:  # while waiting for the API
        return INTERRUPTED
    finally:
        lock.release()


def already_running(exc: AlreadyRunningError, settings: Settings) -> int:
    """Say what already runs on this data folder; return the exit code: 0 for this machine's runner, shown instead."""
    if exc.holder == RUNNER and reads_runner_home():
        typer.echo(f"{str(exc)[0].upper()}{str(exc)[1:]}.")
        for line in status_lines(Home(settings.data_dir)):
            typer.echo(line)
        return 0
    hint = "" if exc.holder == RUNNER else "; give it a data folder of its own (`FACT_DATA_DIR`)"
    typer.echo(f"error: {exc}{hint}", err=True)
    return 1


def _with_public_temporal(settings: Settings, machine_id: str | None) -> Settings:
    headers = runner_headers(settings, machine_id)
    with httpx.Client(base_url=settings.api_url, headers=headers, timeout=HTTP_TIMEOUT_S) as http:
        return resolved(settings, partial(read_public, http), _log)


def _log(line: str) -> None:
    emit("fact", len("fact"), line)


def pinned_worker(  # noqa: PLR0913
    settings: Settings,
    role: str,
    options: list[str],
    checkout: Path,
    generation: Generation,
    *,
    packaged: bool = False,
) -> list[ChildSpec]:
    """
    Return `role`'s worker of a generation, from its version; a runner joins with this one's API and credential.

    A `packaged` version is a venv without a checkout (`fact.cli.version_venvs`): it is told its factory SHA, and
    reads this runner's settings, with the Temporal the API gave it (`fact.cli.public_temporal`). A pin is a checkout, which is its own factory SHA (the image's `FACT_FACTORY_SHA`
    names the image's, not the pin's) and reads its own `fact.yaml`.
    """
    child = worker_command(settings, role, checkout, generation)
    argv = [*child.argv, *options]
    if packaged:
        env = {**child.env, **launched_env(settings), **temporal_env(settings.temporal)}
        env[FACTORY_SHA_VAR] = checkout.name
        return [replace(child, argv=argv, env=env)]
    env = {**child.env, **(runner_env(settings) if role == "runner" else {})}
    return [replace(child, argv=argv, env=env, unset=(*child.unset, FACTORY_SHA_VAR))]


def runs_from_checkout() -> bool:
    """Return whether this CLI runs from a checkout of fact (a clone, or a `fact use` pin), not installed packages."""
    return (REPO_ROOT / ".git").exists()


def _supervise(  # noqa: PLR0913
    settings: Settings,
    role: str,
    options: list[str],
    uv: str,
    machine_id: str | None,
    *,
    launcher: int | None = None,
    in_version: bool = False,
) -> int:
    log, runner = _log, role == "runner"
    packaged = runner and (in_version or not runs_from_checkout())
    run_dir = RunDir(settings.data_dir / "run")
    headers = runner_headers(settings, machine_id) if runner else auth_headers(settings)
    in_use = partial(drainage.versions_in_use, settings, headers=headers)
    repo: Path | None = None  # the repository the factory pins are worktrees of: none for venvs
    if packaged:  # each version a venv of the four packages: no clone of fact
        prepare: Callable[[str], Path] = partial(version_venvs.install, settings, uv=uv)
        workers = Generations(
            settings,
            worker_spec=partial(pinned_worker, settings, role, options, packaged=True),
            api_spec=None,  # the API runs elsewhere, and leads
            in_use=in_use,
            ready=version_venvs.ready,
            log=log,
            locate=partial(version_venvs.version_dir, settings),
            current=partial(version_venvs.current_version, settings),
        )
        set_current: Callable[[str], None] | None = partial(version_venvs.set_current, settings)
    else:
        workers = Generations(
            settings,
            worker_spec=partial(pinned_worker, settings, role, options),
            api_spec=None,
            in_use=in_use,
            ready=lambda checkout: (checkout / "pyproject.toml").is_file() and venv_python(checkout).exists(),
            log=log,
        )
        set_current = None
        try:  # a runner's checkout is where it runs from, never a clone
            repo = REPO_ROOT if runner else factory_repo(settings)
        except PinError as exc:
            typer.echo(f"error: {exc}", err=True)
            return 1
        prepare = partial(prepare_version, settings, uv=uv, repo=repo)
    with httpx.Client(base_url=settings.api_url, headers=headers, timeout=HTTP_TIMEOUT_S) as http:
        follower = ApiFollower(
            settings,
            read=reader(http),
            prepare=prepare,
            workers=workers,
            runner=runner,
            log=log,
            set_current=set_current,
        )
        try:
            specs = follower.start(run_dir)
        except KeyboardInterrupt:
            return INTERRUPTED
        except PinError as exc:
            typer.echo(f"error: {exc}", err=True)
            return 1
        restarters: list[Restarter] = [follower, workers]
        if packaged:
            restarters.insert(0, _version_restart(settings, log, launcher=launcher, in_version=in_version))
        elif not runner:  # only the control worker stops and restarts the old versions' runs
            restarters.append(CloudUpgrade(settings, workers=workers, log=log))
        machine = _machine(packaged=packaged, runner=runner, repo=repo, in_version=in_version)
        sweep = leftovers.pass_of(settings, machine, headers=headers, log=log)
        restarters.append(DrainedCleanup(workers=workers, run_dir=run_dir, sweep=sweep, log=log))
        return run_all(specs, run_dir, chain(*restarters), workers.exited)


def _machine(*, packaged: bool, runner: bool, repo: Path | None, in_version: bool) -> leftovers.Machine:
    """Return what this supervisor's machine holds, and the version it runs from, which its cleanup keeps."""
    if packaged:
        own = Path(sys.prefix).parent.name if in_version else None  # `versions/<sha>/.venv`
    else:
        own = factory_sha() if runs_from_checkout() else None  # a pin's checkout, or a clone of fact
    return leftovers.Machine(packaged=packaged, runner=runner, repo=repo, own=own)


def _version_restart(
    settings: Settings, log: Callable[[str], None], *, launcher: int | None, in_version: bool
) -> SelfRestart:
    """Exit with `RESTART` once another version is current, for the launcher to run `fact runner` from its venv."""
    running = Path(sys.prefix).parent.name if in_version else None  # `versions/<sha>/.venv`
    return SelfRestart(
        settings,
        running=running,
        repo=Path(),
        log=log,
        launcher=launcher,
        current=partial(version_venvs.current_version, settings),
        runs=version_venvs.runs_in_version,
        differs=lambda _old, _new: True,  # no checkout to diff the CLI in: any other version restarts
    )
