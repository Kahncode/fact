"""
`fact runner` and `fact control`: run a runner, or the control worker, in the foreground, following the API's version.

A runner runs everything that touches a workspace for its pool's runs (`python -m fact.worker --role runner`), the
control worker the workflows and the control activities (`--role control`, what the `control-worker` image runs),
with this checkout's settings (`settings.api_url` and `temporal.address`) until Ctrl-C (`docs/spec/19-cloud.md`,
Control and runners). `fact dev` starts both itself, so in development you never type them.

Both follow the API's version (`fact.cli.api_follow`): each version is its own worker generation, the API's version newest and each older one with open runs until Temporal reports it
drained (`fact.cli.generations`); the control worker also stops the runs an older version keeps in a long wait, and
those past the drain limit, and starts their tasks again on the current one (`fact.cli.cloud_upgrade`).

An installed runner (`fact-cli` installed with uv, no checkout of fact) needs no checkout: each version it follows is a
venv of its own holding `fact-cli`, `fact-worker`, `fact-sdk` and `fact-core` at that SHA (`fact.cli.version_venvs`),
removed once drained. Its `fact` is a thin launcher: it runs `fact runner --in-version` from the current version's venv, which supervises and exits for its
launcher to start it again from each new version, adopting the workers (`fact.cli.relaunch`); before any version is
installed (or for one older than this) the launcher supervises itself. Every process it starts reads the launcher's
settings (`FACT_CONFIG`). Such a runner cannot load the factory project (`_factory`), which the worker reads from
`factory/.fact` of a checkout. A `fact runner` run from a checkout of fact runs each version from a pin of that
checkout (`fact.cli.worker_pins`), as before, and never clones; the control worker too, from a clone of
`upgrade.repository` where its image has no checkout.
`fact runner --no-follow` runs this checkout's runner instead, as one process. `fact runner --github-run <run id>` is a
GitHub runners job (`templates/fact-runner.yaml` of `fact.worker`): this checkout's runner serving that run alone until
it ends, with the credentials the job's OIDC token gets and nothing but the run id, step names and exit codes on its
output (`fact.worker.github_job_role`).

A runner serves one or more pools, each keyed `<project>/<pool>` with its own pool token and slots: exactly `--pool`
(repeatable, each with its `--token`) and `runner.pools` in its settings, each run as its entry says; with none it says
so and exits (the factory's own credential is never a runner credential). A pool's slots (`--slots`, for every pool
without its own) default to 1, its machine id (`--machine-id`) to the host name.

A runner on a machine outside the cloud joins with its pool tokens alone: `--api <url> --pool <project>/<pool> --token
<pool token>`, one `--token` per `--pool` in the same order (or `FACT_API__URL` and `runner.pools`, each entry naming
the `.env` variable holding its token). Every call it makes, the version follow included, carries the tokens and its
machine id (`fact.core.runner_auth`), and each pinned runner it starts gets the same API, pools and tokens.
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
from fact.cli import drainage, runner_home, runner_service, version_venvs
from fact.cli.api_client import HTTP_TIMEOUT_S
from fact.cli.api_follow import ApiFollower, reader
from fact.cli.cloud_upgrade import CloudUpgrade
from fact.cli.console import emit
from fact.cli.dev_commands import plain_env, worker_command
from fact.cli.dev_lock import LOCK_NAME, AlreadyRunningError, DevLock
from fact.cli.generations import Generations
from fact.cli.processes import ChildSpec, RunDir
from fact.cli.relaunch import SelfRestart, launch
from fact.cli.supervisor import INTERRUPTED, Restarter, chain, run_all
from fact.cli.use import PinError, venv_python
from fact.cli.worker_pins import factory_repo, prepare_version
from fact.core.factory_sha import FACTORY_SHA_VAR
from fact.core.generations import Generation
from fact.core.local_auth import auth_headers
from fact.core.runner_auth import API_URL_VAR, NO_POOL, runner_env, runner_headers, token_problem
from fact.core.runner_settings import RunnerPool
from fact.core.settings import CONFIG_VAR, REPO_ROOT, Settings, config_file, get_settings
from pydantic import SecretStr, ValidationError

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
        int | None, typer.Option(min=1, help="Workspaces held at once per pool without its own slots (default: 1).")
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


app.command("join")(runner_home.join)
app.command("leave")(runner_home.leave)
app.command("status")(runner_home.status)
app.command("start")(runner_home.start)
app.command("stop")(runner_home.stop)
app.command("uninstall")(runner_home.uninstall)
service_app = typer.Typer(help="Install or remove the runner's user service (it starts at sign-in).")
service_app.command("install")(runner_home.service_install)
service_app.command("uninstall")(runner_home.service_uninstall)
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
    options: list[str] = []  # its pools and tokens go in the environment (`runner_env`), never on a command line
    for flag, value in (("--slots", slots), ("--machine-id", machine_id)):
        if value is not None:
            options += [flag, str(value)]
    typer.echo(f"fact runner: API {settings.api_url}, Temporal {settings.temporal.address} (Ctrl-C to stop)")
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
    lock = DevLock(settings.data_dir / LOCK_NAME)
    try:  # refuse at once while another one runs, before installing anything
        lock.acquire()
    except AlreadyRunningError as exc:
        typer.echo(f"error: {exc}; give it a data folder of its own (`FACT_DATA_DIR`)", err=True)
        return 1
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


def launched_env(settings: Settings) -> dict[str, str]:
    """Return what a process run from a version's venv needs to read this runner's settings, API and credential."""
    return {**runner_env(settings), CONFIG_VAR: str(config_file().resolve())}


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


def with_credential(settings: Settings, api: str | None, pools: list[str], tokens: list[str]) -> Settings:
    """
    Return the settings with `--api` as `api.url` and each `--pool` (with its `--token`) in `runner.pools`.

    `ValueError` for tokens not one per pool, or a pool not `<project>/<pool>`. A pool named here with a token replaces
    its entry's token; without one it keeps its entry's (its `token_env`); either keeps how the entry runs the pool
    (`type`, limits, slots). The others stay when they have a token: one without (such as `fact.yaml`'s entry of a
    factory pool, whose token only `fact dev` makes) is dropped, so it does not stop the runner serving the named ones.
    """
    if tokens and len(tokens) != len(pools):
        msg = f"{len(tokens)} --token for {len(pools)} --pool: give one token per pool, in the same order"
        raise ValueError(msg)
    update: dict[str, object] = {}
    if api is not None:
        update["api"] = settings.api.model_copy(update={"url": api})
    if pools:
        existing = {e.pool: e for e in settings.runner.pools}
        try:
            named = [_named(p, existing.get(p), SecretStr(tokens[i]) if tokens else None) for i, p in enumerate(pools)]
        except ValidationError as exc:
            msg = f"--pool names a pool as <project>/<pool>: {', '.join(pools)}"
            raise ValueError(msg) from exc
        kept = [e for e in settings.runner.pools if e.pool not in set(pools) and e.pool_token() is not None]
        update["runner"] = settings.runner.model_copy(update={"pools": [*kept, *named]})
    return settings.model_copy(update=update) if update else settings


def _named(pool: str, entry: RunnerPool | None, token: SecretStr | None) -> RunnerPool:
    """Return the entry of a `--pool`: its settings' entry (or a new one), with `token` when the command line has one."""
    if entry is None:
        return RunnerPool(pool=pool, token=token)
    return entry if token is None else entry.model_copy(update={"token": token, "token_env": None})


def control() -> None:
    """Run the control worker in the foreground, following the API's version, until Ctrl-C (the control-worker image)."""
    settings = get_settings()
    typer.echo(f"fact control: API {settings.api_url}, Temporal {settings.temporal.address} (Ctrl-C to stop)")
    raise typer.Exit(_exit_code(follow_api(settings, "control", [])))


def _exit_code(code: int) -> int:
    return 0 if code == INTERRUPTED else code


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
    lock = DevLock(settings.data_dir / LOCK_NAME)  # one supervisor per data folder, `fact dev` included
    try:
        lock.acquire()
    except AlreadyRunningError as exc:
        typer.echo(f"error: {exc}; give it a data folder of its own (`FACT_DATA_DIR`)", err=True)
        return 1
    try:
        return _supervise(settings, role, options, uv, machine_id, launcher=launcher, in_version=in_version)
    finally:
        lock.release()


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
    reads this runner's settings. A pin is a checkout, which is its own factory SHA (the image's `FACT_FACTORY_SHA`
    names the image's, not the pin's) and reads its own `fact.yaml`.
    """
    child = worker_command(settings, role, checkout, generation)
    argv = [*child.argv, *options]
    if packaged:
        env = {**child.env, **launched_env(settings), FACTORY_SHA_VAR: checkout.name}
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
    def log(line: str) -> None:
        emit("fact", len("fact"), line)

    runner = role == "runner"
    packaged = runner and (in_version or not runs_from_checkout())
    run_dir = RunDir(settings.data_dir / "run")
    if packaged:  # each version a venv of the four packages: no clone of fact
        prepare: Callable[[str], Path] = partial(version_venvs.install, settings, uv=uv)
        workers = Generations(
            settings,
            worker_spec=partial(pinned_worker, settings, role, options, packaged=True),
            api_spec=None,  # the API runs elsewhere, and leads
            in_use=lambda versions: drainage.versions_in_use(settings, versions),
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
            in_use=lambda versions: drainage.versions_in_use(settings, versions),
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
    headers = runner_headers(settings, machine_id) if runner else auth_headers(settings)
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
            restarters.append(version_venvs.VersionPruner(settings, workers=workers, run_dir=run_dir, log=log))
        elif not runner:  # only the control worker stops and restarts the old versions' runs
            restarters.append(CloudUpgrade(settings, workers=workers, log=log))
        return run_all(specs, run_dir, chain(*restarters), workers.exited)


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
