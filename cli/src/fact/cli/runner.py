"""
`fact runner` and `fact control`: run a runner, or the control worker, in the foreground, following the API's version.

A runner runs everything that touches a workspace for its pool's runs (`python -m fact.worker --role runner`), the
control worker the workflows and the control activities (`--role control`, what the `control-worker` image runs),
with this checkout's settings (`settings.api_url` and `temporal.address`) until Ctrl-C
(`docs/spec/project-isolation.md`, Control and runners). `fact dev` starts both itself, so in development you never type
them.

Both follow the API's version (`fact.cli.api_follow`): each version is its own worker generation, the API's version newest and each older one with open runs until Temporal reports it
drained (`fact.cli.generations`); the control worker also stops the runs an older version keeps in a long wait, and
those past the drain limit, and starts their tasks again on the current one (`fact.cli.cloud_upgrade`).

An installed runner (`fact-cli` installed with uv, no checkout of fact) needs no checkout: each version it follows is a
venv of its own holding `fact-cli`, `fact-worker`, `fact-sdk` and `fact-core` at that SHA (`fact.cli.version_venvs`),
removed once drained. Its `fact` is a thin launcher: it runs `fact runner --in-version` from the current version's venv, which supervises and exits for its
launcher to start it again from each new version, adopting the workers (`fact.cli.relaunch`); before any version is
installed (or for one older than this) the launcher supervises itself. Every process it starts reads the launcher's
settings (`FACT_CONFIG`), and connects to the Temporal the API gives (`fact.cli.public_temporal`) unless those name one.
It serves the factory project (`_factory`) too, its `factory/.fact` fetched at that SHA
(`fact.worker.factory_loader`). A `fact runner` run from a checkout of fact runs each version from a pin of that
checkout (`fact.cli.worker_pins`), as before, and never clones; the control worker too, from a clone of
`upgrade.repository` where its image has no checkout.
`fact runner --no-follow` runs this checkout's runner instead, as one process. `fact runner --github-run <run id>` is a
GitHub runners job (`templates/fact-runner.yaml` of `fact.worker`): this checkout's runner serving that run alone until
it ends, with the credentials the job's OIDC token gets and nothing but the run id, step names and exit codes on its
output (`fact.worker.github_job_role`).

A runner serves one or more pools, each keyed `<project>/<pool>` with its own pool token: exactly `--pool`
(repeatable, each with its `--token`) and `runner.pools` in its settings, each run as its entry says; with none it says
so and exits (the factory's own credential is never a runner credential). The machine's slots
(`--slots`, else `runner.slots`) default to 1, its machine id (`--machine-id`) to the host name.

A runner on a machine outside the cloud joins with its pool tokens alone: `--api <url> --pool <project>/<pool> --token
<pool token>`, one `--token` per `--pool` in the same order (or `FACT_API__URL` and `runner.pools`, each entry naming
the `.env` variable holding its token). Every call it makes, the version follow included, carries the tokens and its
machine id (`fact.core.runner_auth`), and each pinned runner it starts gets the same API, pools and tokens.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer
from fact.cli import runner_home, runner_home_commands, runner_join, runner_service, runner_update, version_venvs
from fact.cli.dev_commands import plain_env
from fact.cli.dev_lock import LOCK_NAME, RUNNER, AlreadyRunningError, DevLock
from fact.cli.relaunch import launch
from fact.cli.runner_credential import with_credential
from fact.cli.runner_follow import already_running, follow_api, launched_env, runs_from_checkout
from fact.cli.supervisor import INTERRUPTED
from fact.cli.use import PinError, venv_python
from fact.core.runner_auth import API_URL_VAR, NO_POOL, runner_env, token_problem
from fact.core.settings import Settings, get_settings, reads_runner_home

app = typer.Typer(help="Run this machine's runner, or join, leave and show the pools it serves.")


@app.callback(invoke_without_command=True)
def runner(  # noqa: PLR0913 - its command-line options
    ctx: typer.Context,
    *,
    pool: Annotated[
        list[str] | None,
        typer.Option(help="A pool to serve, <project>/<pool>, with its --token (repeatable; beside `runner.pools`)."),
    ] = None,
    slots: Annotated[
        int | None,
        typer.Option(
            min=1,
            help="Runs this machine takes at once, of any pool (default: `runner.slots`, else 1; given here, it stays until the runner stops).",
        ),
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
        list[str] | None,
        typer.Option(
            help="Each --pool's token, in the same order: the runner's only credential (default: `runner.pools`).",
            show_default=False,
        ),
    ] = None,
    github_run: Annotated[
        str | None, typer.Option(help="A GitHub runners job: serve this run alone, until it ends.")
    ] = None,
    job: Annotated[
        tuple[str, str] | None,
        typer.Option(help="With --github-run: the run's factory SHA and home SHA.", show_default=False),
    ] = None,
    in_version: Annotated[bool, typer.Option("--in-version", hidden=True)] = False,
    launcher: Annotated[int | None, typer.Option("--launcher", hidden=True)] = None,
    service_home: Annotated[Path | None, typer.Option("--service-home", hidden=True)] = None,
) -> None:
    """Run a runner in the foreground against `settings.api_url` and Temporal, until Ctrl-C."""
    if ctx.invoked_subcommand is not None:  # `join`, `leave`, `status`, `service`, ...
        return
    if service_home is not None:  # run by the user service (`fact.cli.runner_service`)
        serve_home(service_home)
        if sys.platform == "win32":  # Task Scheduler does not restart it: keep the runner here, with no window
            runner_service.keep_running(runner_service.runner_argv())
            return
    run_runner(
        pool=pool,
        slots=slots,
        machine_id=machine_id,
        follow=follow,
        api=api,
        token=token,
        github_run=github_run,
        job=job,
        in_version=in_version,
        launcher=launcher,
    )


app.command("join")(runner_join.join)
app.command("configure")(runner_join.configure)
app.command("leave")(runner_home_commands.leave)
app.command("status")(runner_home_commands.status)
app.command("start")(runner_home_commands.start)
app.command("stop")(runner_home_commands.stop)
app.command("uninstall")(runner_home_commands.uninstall)
app.command("update")(runner_update.update)
service_app = typer.Typer(help="Install or remove the runner's user service (it starts at sign-in).")
service_app.command("install")(runner_home_commands.service_install)
service_app.command("uninstall")(runner_home_commands.service_uninstall)
app.add_typer(service_app, name="service")

SERVICE_LOG_MAX_BYTES = 10_000_000


def serve_home(folder: Path) -> None:
    """
    Make this process the user service's runner of the home `folder`: its settings, and its output in the service log.

    The service has no console (`pythonw.exe` on Windows), so stdout and stderr, and those of the processes it starts,
    go to `<home>/run/runner-service.log` (the previous one kept as `.log.1` once it passes 10 MB).
    """
    runner_home.use_home(folder)
    log = folder / runner_service.SERVICE_LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    if log.is_file() and log.stat().st_size > SERVICE_LOG_MAX_BYTES:
        log.replace(log.with_name(f"{log.name}.1"))
    stream = log.open("a", encoding="utf-8", buffering=1)
    os.dup2(stream.fileno(), 1)
    os.dup2(stream.fileno(), 2)
    sys.stdout = sys.stderr = stream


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
        code = follow_api(settings, "runner", options, machine_id=machine_id, launcher=launcher, in_version=True)
    elif runs_from_checkout():  # each version a pin of this checkout, supervised here
        code = follow_api(settings, "runner", options, machine_id=machine_id)
    else:  # installed: a thin launcher
        code = launch_runner(settings, options, machine_id)
    raise typer.Exit(_exit_code(code))


def _runner_settings(api: str | None, pools: list[str], tokens: list[str]) -> Settings:
    """Return the settings with the command line's API and pools; exit 2 on pools and tokens that do not pair up."""
    try:
        settings = with_credential(get_settings(), api, pools, tokens)
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from None
    if not settings.runner.pools:
        typer.echo(f"error: {NO_POOL}", err=True)
        raise typer.Exit(2)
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

    def child_argv(version: Path) -> list[str]:
        return [str(venv_python(version)), "-m", "fact.cli.main", "runner", *options, *hidden]

    def current() -> Path | None:
        try:
            return version_venvs.current_version(settings)
        except PinError:
            return None

    def supervise() -> int:
        return follow_api(settings, "runner", options, machine_id=machine_id)

    return launch(settings, child_argv, env, supervise, current=current, runs=version_venvs.runs_in_version)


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


def control() -> None:
    """Run the control worker in the foreground, following the API's version, until Ctrl-C (the control-worker image)."""
    settings = get_settings()
    typer.echo(f"fact control: API {settings.api_url}, Temporal {settings.temporal.address} (Ctrl-C to stop)")
    raise typer.Exit(_exit_code(follow_api(settings, "control", [])))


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
