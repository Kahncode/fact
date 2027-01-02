"""
Running a runner: `fact runner`'s own run (`fact.cli.runner`), and `fact runner join --no-service`'s.

It follows the API's version, supervised here or by an installed runner's thin launcher, or runs this checkout's
runner as one process (`--no-follow`, a GitHub runners job).
"""

import os
import subprocess
import sys
from pathlib import Path

import typer
from fact.cli import version_venvs
from fact.cli.dev_commands import plain_env
from fact.cli.dev_lock import LOCK_NAME, RUNNER, AlreadyRunningError, DevLock
from fact.cli.relaunch import launch, run_cli
from fact.cli.runner_credential import with_credential
from fact.cli.runner_follow import already_running, follow_api, launched_env, runs_from_checkout
from fact.cli.supervisor import INTERRUPTED
from fact.cli.use import PinError, venv_python
from fact.core.runner_auth import API_URL_VAR, NO_POOL, runner_env, token_problem
from fact.core.settings import Settings, config_file, get_settings, reads_runner_home


def run_runner(  # noqa: PLR0913 - the command line's options
    *,
    pool: list[str] | None = None,
    slots: int | None = None,
    machine_id: str | None = None,
    follow: bool = True,
    api: str | None = None,
    token: list[str] | None = None,
    github_run: str | None = None,
    job: tuple[str, str] | None = None,
    in_version: bool = False,
    launcher: int | None = None,
) -> None:
    """Run the runner (`fact runner`'s options); exits with its code (`typer.Exit`)."""
    if github_run is not None:
        raise typer.Exit(github_job(api, github_run, job))
    settings = _runner_settings(api, pool or [], token or [])
    if slots is None and not reads_runner_home():  # a version's own `fact.yaml` may say others: this one's go with it
        slots = settings.runner.slots
    options: list[str] = []  # its pools and tokens go in the environment (`runner_env`), never on a command line
    for flag, value in (("--slots", slots), ("--machine-id", machine_id)):
        if value is not None:
            options += [flag, str(value)]
    known = runs_from_checkout() or "address" in settings.temporal.model_fields_set  # else the API says where it is
    temporal = f", Temporal {settings.temporal.address}" if known else ""
    typer.echo(f"fact runner: API {settings.api_url}{temporal} (Ctrl-C to stop)")
    if not follow:
        argv = [sys.executable, "-m", "fact.worker", "--role", "runner", *options]
        raise typer.Exit(run_until_drained(argv, {**os.environ, **runner_env(settings)}))
    if in_version:  # run by the launcher from the current version's venv
        code = follow_api(settings, options, machine_id=machine_id, launcher=launcher, in_version=True)
    elif runs_from_checkout():  # each version a pin of this checkout, supervised here
        code = follow_api(settings, options, machine_id=machine_id)
    else:  # installed: a thin launcher
        code = launch_runner(settings, options, machine_id)
    raise typer.Exit(_exit_code(code))


def _runner_settings(api: str | None, pools: list[str], tokens: list[str]) -> Settings:
    """Return the settings with the command line's API and pools; exit 2 on pools and tokens that do not pair up, or no pool."""
    try:
        settings = with_credential(get_settings(), api, pools, tokens)
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from None
    if not settings.runner.pools:
        if not (reads_runner_home() and config_file().is_file()):
            typer.echo(f"error: {NO_POOL}", err=True)
            raise typer.Exit(2)
        typer.echo("No pool is joined: the runner waits for `fact runner join`.")  # its last one left, or was revoked
    if problem := token_problem(settings):
        typer.echo(f"error: {problem}", err=True)
        raise typer.Exit(2)
    return settings


def launch_runner(settings: Settings, options: list[str], machine_id: str | None) -> int:
    """Run `fact runner` from the current version's venv each time it asks, or supervise here (`fact.cli.relaunch`)."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    lock = DevLock(settings.data_dir / LOCK_NAME, RUNNER)
    try:  # refuse at once while another one runs, before installing anything
        lock.acquire()
    except AlreadyRunningError as exc:
        return already_running(exc, settings)
    lock.release()
    hidden = ["--in-version", "--launcher", str(os.getpid())]
    # the pool token goes in the environment, never on a command line
    env = {**plain_env(os.environ), **launched_env(settings)}

    def current() -> Path | None:
        try:
            return version_venvs.current_version(settings)
        except PinError:
            return None

    def run() -> int:
        version = current()
        if version is None or not version_venvs.runs_in_version(version):
            return follow_api(settings, options, machine_id=machine_id)  # here, until one is installed
        return run_cli([str(venv_python(version)), "-m", "fact.cli.main", "runner", *options, *hidden], env)

    return launch(run)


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


def _exit_code(code: int) -> int:
    return 0 if code == INTERRUPTED else code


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
