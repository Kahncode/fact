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
`fact runner --no-follow` runs this checkout's runner instead, as one process. `fact runner --github-run <run id>` is a
GitHub runners job (`templates/fact-runner.yaml` of `fact.worker`): this checkout's runner serving that run alone until
it ends, with the credentials the job's OIDC token gets and nothing but the run id, step names and exit codes on its
output (`fact.worker.github_job_role`). A
runner's slots (`--slots`) default to the pool's `max_concurrent_runs`, its machine id (`--machine-id`) to the host name.

A runner on a machine outside the cloud joins with its pool token alone: `--api <url> --token <pool token>` (or
`FACT_API__URL` and `FACT_POOL_TOKEN` in its `.env`). Every call it makes, the version follow included, carries the
token and its machine id (`fact.core.runner_auth`), and each pinned runner it starts gets the same API and token.
"""

import os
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
from fact.core.runner_auth import API_URL_VAR, runner_env, runner_headers
from fact.core.settings import Settings, get_settings
from pydantic import SecretStr


def runner(  # noqa: PLR0913 - its command-line options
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
    api: Annotated[
        str | None, typer.Option(help="The factory API's URL (default: `api.url`, `FACT_API__URL`).")
    ] = None,
    token: Annotated[
        str | None,
        typer.Option(
            help="The pool's token, the runner's only credential (default: `FACT_POOL_TOKEN`).", show_default=False
        ),
    ] = None,
    github_run: Annotated[
        str | None, typer.Option(help="A GitHub runners job: serve this run alone, until it ends.")
    ] = None,
    job: Annotated[
        tuple[str, str] | None,
        typer.Option(help="With --github-run: the run's factory SHA and home SHA.", show_default=False),
    ] = None,
) -> None:
    """Run a runner in the foreground against `settings.api_url` and Temporal, until Ctrl-C."""
    if github_run is not None:
        raise typer.Exit(github_job(api, github_run, job))
    settings = with_credential(get_settings(), api, token)
    if settings.pool_token is not None and pool is None:
        typer.echo("error: a runner joining with a pool token serves that token's pool: name it with --pool", err=True)
        raise typer.Exit(2)
    options: list[str] = []
    for flag, value in (("--pool", pool), ("--slots", slots), ("--machine-id", machine_id)):
        if value is not None:
            options += [flag, str(value)]
    typer.echo(f"fact runner: API {settings.api_url}, Temporal {settings.temporal.address} (Ctrl-C to stop)")
    if not follow:
        argv = [sys.executable, "-m", "fact.worker", "--role", "runner", *options]
        raise typer.Exit(run_until_drained(argv, {**os.environ, **runner_env(settings)}))
    raise typer.Exit(_exit_code(follow_api(settings, "runner", options, machine_id=machine_id)))


def github_job(api: str | None, run_id: str, shas: tuple[str, str] | None) -> int:
    """Run the GitHub runners job of `run_id` from this checkout, in the home checked out here; return its exit code."""
    if shas is None:
        typer.echo("error: --github-run needs --job <factory SHA> <home SHA>", err=True)
        return 2
    typer.echo(f"fact runner: GitHub job of run {run_id}")
    argv = [sys.executable, "-m", "fact.worker", "--role", "github-job", "--run-id", run_id]
    argv += ["--factory-sha", shas[0], "--home-sha", shas[1], "--checkout", str(Path.cwd())]
    env = {**os.environ, **({API_URL_VAR: api} if api is not None else {})}
    return run_until_drained(argv, env)


def with_credential(settings: Settings, api: str | None, token: str | None) -> Settings:
    """Return the settings with `--api` as `api.url` and `--token` as `pool_token`, each when given."""
    update: dict[str, object] = {}
    if api is not None:
        update["api"] = settings.api.model_copy(update={"url": api})
    if token is not None:
        update["pool_token"] = SecretStr(token)
    return settings.model_copy(update=update) if update else settings


def control() -> None:
    """Run the control worker in the foreground, following the API's version, until Ctrl-C (the control-worker image)."""
    settings = get_settings()
    typer.echo(f"fact control: API {settings.api_url}, Temporal {settings.temporal.address} (Ctrl-C to stop)")
    raise typer.Exit(_exit_code(follow_api(settings, "control", [])))


def _exit_code(code: int) -> int:
    return 0 if code == INTERRUPTED else code


def follow_api(settings: Settings, role: str, options: list[str], *, machine_id: str | None = None) -> int:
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
        return _supervise(settings, role, options, uv, machine_id)
    finally:
        lock.release()


def pinned_worker(
    settings: Settings, role: str, options: list[str], checkout: Path, generation: Generation
) -> list[ChildSpec]:
    """Return `role`'s worker of a generation, from its pin; a runner joins with this one's API and credential."""
    child = worker_command(settings, role, checkout, generation)
    env = {**child.env, **(runner_env(settings) if role == "runner" else {})}
    # a pin is its own factory SHA: the image's `FACT_FACTORY_SHA` names the image's, not the pin's
    return [replace(child, argv=[*child.argv, *options], env=env, unset=(*child.unset, FACTORY_SHA_VAR))]


def _supervise(settings: Settings, role: str, options: list[str], uv: str, machine_id: str | None) -> int:
    def log(line: str) -> None:
        emit("fact", len("fact"), line)

    runner = role == "runner"
    workers = Generations(
        settings,
        worker_spec=partial(pinned_worker, settings, role, options),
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
    headers = runner_headers(settings, machine_id) if runner else auth_headers(settings)
    with httpx.Client(base_url=settings.api_url, headers=headers, timeout=HTTP_TIMEOUT_S) as http:
        follower = ApiFollower(settings, read=reader(http), prepare=prepare, workers=workers, runner=runner, log=log)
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


def run_until_drained(argv: list[str], env: dict[str, str] | None = None) -> int:
    """
    Run the runner and wait for it to exit, however many Ctrl-Cs arrive; return its exit code.

    The runner gets each Ctrl-C too (the terminal sends it to the whole process group) and drains its workers, so a
    running agent step ends `AGENT_INTERRUPTED`; `subprocess.call` would kill it a moment after the first one.
    """
    child = subprocess.Popen(argv, env=env)  # noqa: S603 - this interpreter, fixed arguments
    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:
            continue  # the runner drains: keep waiting for it
