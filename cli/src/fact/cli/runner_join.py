"""
`fact runner join` and `configure`: set this machine up to run a pool, by asking (`connecting-a-runner.md`).

`join` adds a pool to the runner home, after the API took its token, and `configure` changes what every pool shares
(All pools: slots, harnesses, sign-ins, usage reserves) or one pool joined. With a person at the terminal they ask what the options do not say (`fact.cli.runner_setup`); with
`--yes`, or no terminal, they ask nothing, and `configure` changes what its options name alone. A runner running reads
the home again within a second of a change (`fact.worker.runner_config.keep_reading`), so neither needs a restart:
`join` waits up to `JOIN_WAIT_S` for its pool to be connected, then shows the status. With no runner running, `join`
installs the runner's user service when missing and starts it (`fact.cli.runner_service`; `--no-service`: the runner
in the foreground), waiting for it only when asking (`CONNECT_WAIT_S`: a first start installs a version). Never prints
a token or a secret.

With `--dev` both set up `fact dev`'s own runner instead, in the files of the checkout they run from
(`fact.cli.runner_dev_home`): no service, no secret for one pool alone, any Docker, and `fact dev` must be running.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer
from fact.cli import prompts, runner_home_commands
from fact.cli.prompts import Option, Prompts, TerminalPrompts
from fact.cli.runner_dev_home import dev_home
from fact.cli.runner_docker import check_docker_pool, limits_notice
from fact.cli.runner_home_pools import Machine, add_pool, change_pool, check_join, copy_env_file
from fact.cli.runner_home_status import CONNECT_WAIT_S, runner_running, status_lines, wait_connected
from fact.cli.runner_service import ServiceError
from fact.cli.runner_setup import MachineSetup, PoolSetup
from fact.cli.runner_version import api_url, warn_outdated
from fact.core.runner_home import pool_env_file, runner_home
from fact.core.runner_home_files import Home, HomeError
from fact.core.runner_settings import RunType
from fact.core.settings import get_settings

# how long `join --dev` waits: `fact dev` starts its runner for the first pool, which takes a minute with no GitHub App
DEV_WAIT_S = 90.0
JOIN_WAIT_S = 15.0  # how long `join` waits for a running runner to connect its pool: it reads the home within a second
NOTHING_GIVEN = "without a terminal to ask in, name what to change: --slots, --type or --env-file"
NO_API = "Missing option '--api' (the factory API's URL), or --dev for the factory `fact dev` runs here"
DEV_REFUSES = (
    "--dev takes no --api, --env-file or --no-service: it uses this factory's API and `fact dev`'s runner, and each "
    "sign-in is for every local project"
)
PROMPTS: Callable[[], Prompts] = TerminalPrompts  # tests put a stand-in here

RunTypeOption = Annotated[RunType | None, typer.Option("--type", help="How this machine runs the pool.")]
SlotsOption = Annotated[
    int | None, typer.Option(min=1, help="Runs this machine takes at once, shared by every pool it serves.")
]
EnvFileOption = Annotated[
    Path | None, typer.Option(help="A file of secrets for this pool alone, copied to the pool's env file.")
]

DevOption = Annotated[
    bool, typer.Option("--dev", help="Set up `fact dev`'s own runner, in this checkout's fact.local.yaml and .env.")
]


def _fail(message: object) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(1)


def join(  # noqa: PLR0913 - its command-line options
    *,
    pool: Annotated[str, typer.Option(help="The pool to join, <project>/<pool>.")],
    token: Annotated[str, typer.Option(help="The pool's token, from its project's Settings, Runners.")],
    api: Annotated[str | None, typer.Option(help="The factory API's URL (required without --dev).")] = None,
    dev: DevOption = False,
    run_type: RunTypeOption = None,
    slots: SlotsOption = None,
    env_file: EnvFileOption = None,
    no_service: Annotated[
        bool, typer.Option("--no-service", help="Run the runner in the foreground instead of as a user service.")
    ] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Ask nothing: take the options and the defaults.")] = False,
) -> None:
    """
    Join a pool, asking how this machine runs it; a running runner takes it within seconds.

    Else the runner's user service is installed when missing and started (`--no-service`: the runner runs in the
    foreground, until Ctrl-C).
    """
    if not dev and api is None:
        raise typer.BadParameter(NO_API)
    home = _home(dev=dev, not_dev=api or env_file or no_service)
    api = home.api or api or ""
    machine = Machine(slots)
    asking = prompts.interactive() and not yes
    warn_outdated(api)
    try:
        check_join(home, api=api, pool=pool, token=token)
        if asking:
            typer.echo(f"The factory took the token of {pool}.\n")
            run_type, machine = PoolSetup(home, pool, PROMPTS()).join(run_type=run_type, slots=slots)
        elif (run_type or "docker") == "docker":  # its status, below, names the limits Docker cannot apply
            check_docker_pool(pool, any_docker=dev)
        add_pool(home, api=api, pool=pool, token=token, run_type=run_type, machine=machine, env_file=env_file)
    except HomeError as exc:
        raise _fail(exc) from None
    except KeyboardInterrupt:
        typer.echo(f"\nStopped: {pool} is not joined. The same command again asks what is left.", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"Joined {pool}.")
    _connect(home, pool, asking=asking, no_service=no_service)


def _connect(home: Home, pool: str, *, asking: bool, no_service: bool) -> None:
    """Have the runner that serves the home take `pool`: the one running, or the user service, installed when missing."""
    if home.dev:
        _wait(home, pool, "Waiting for `fact dev`'s runner to connect it...", DEV_WAIT_S)
        return
    if runner_running(home.folder):  # it reads the home within a second, and advertises the pool at once
        _wait(home, pool, "Waiting for the runner to connect it...", JOIN_WAIT_S)
        return
    if not asking:
        _show(home, pool)
    _start(home, pool, no_service=no_service)
    if asking:
        _wait(home, pool, "Waiting for the runner to connect; the first time, it installs its fact version...")


def _home(*, dev: bool, not_dev: object) -> Home:
    """
    Return the runner home, or with `dev` this checkout's, as `fact dev`'s runner reads it.

    `not_dev`: the options given that `--dev` refuses. Exits when no `fact dev` runs from here.
    """
    if not dev:
        return Home(runner_home())
    if not_dev:
        raise typer.BadParameter(DEV_REFUSES)
    try:
        return dev_home(get_settings())
    except HomeError as exc:
        raise _fail(exc) from None


def _show(home: Home, pool: str) -> None:
    for line in status_lines(home):
        typer.echo(line)
    typer.echo(
        f"Harnesses sign in with the secrets of {home.dotenv} (for this pool alone: "
        f"{pool_env_file(home.folder, pool)}): `fact runner configure` asks for them."
    )


def _start(home: Home, pool: str, *, no_service: bool) -> None:
    if no_service:
        runner_home_commands.start_runner(home.folder)
        return
    try:
        runner_home_commands.start_service(home.folder)
    except ServiceError as exc:
        msg = (
            f"{pool} is joined, but its runner is not running: {exc}\n"
            "Or run it in the foreground with `fact runner join ... --no-service`."
        )
        raise _fail(msg) from None


def _wait(home: Home, pool: str, waiting: str, timeout_s: float = CONNECT_WAIT_S) -> None:
    """Show the runner's status once it connected for `pool` (within `timeout_s`), or what to look at."""
    typer.echo(waiting)
    connected = wait_connected(home.data_dir, pool, timeout_s=timeout_s)
    typer.echo("")
    for line in status_lines(home):
        typer.echo(line)
    if connected:
        typer.echo(f"\n{pool} is connected. `{home.configure}` changes any of this.")
    else:
        typer.echo(f"\nNot connected yet. {home.not_connected}")


def configure(
    pool: Annotated[str | None, typer.Argument(help="One pool, <project>/<pool> (default: asks).")] = None,
    *,
    run_type: RunTypeOption = None,
    slots: SlotsOption = None,
    env_file: EnvFileOption = None,
    dev: DevOption = False,
) -> None:
    """
    Change what all pools share (slots, harnesses, sign-ins, usage reserves), or how one pool runs and its own sign-ins.

    An option changes that alone and asks nothing else; `--type` and `--env-file` are one pool's.
    """
    home = _home(dev=dev, not_dev=env_file)
    machine = Machine(slots)
    given = run_type is not None or slots is not None or env_file is not None
    try:
        if not given and not prompts.interactive():
            raise HomeError(NOTHING_GIVEN)  # noqa: TRY301 - said as every other problem
        warn_outdated(api_url(home))
        if pool is not None or run_type is not None or env_file is not None:
            pool = _joined(home, pool)
        elif not given:
            pool = PROMPTS().select("What to configure?", [_all_pools(home), *_pool_options(home)], None)
        if not given and pool is None:
            machine = MachineSetup(home, PROMPTS()).ask()
        elif not given and pool is not None:
            run_type = PoolSetup(home, pool, PROMPTS()).ask()
        elif run_type == "docker" and (notice := limits_notice(check_docker_pool(pool or "", any_docker=dev))):
            typer.echo(notice)
        if env_file is not None and pool is not None:
            copy_env_file(home, pool, env_file)
        change_pool(home, pool, run_type=run_type, machine=machine)
    except HomeError as exc:
        raise _fail(exc) from None
    except KeyboardInterrupt:
        typer.echo("\nStopped: only the secrets already given are changed.", err=True)
        raise typer.Exit(1) from None
    applied = "The runner applies it now." if runner_running(home.data_dir) else "`fact runner start` runs it."
    typer.echo(f"Saved. {applied}")


def _all_pools(home: Home) -> Option[str | None]:
    shared = "slots, harnesses, sign-ins" if home.dev else "slots, harnesses, sign-ins and usage reserves"
    return Option(None, "All pools", f"{shared} shared by every pool")


def _pool_options(home: Home) -> list[Option[str | None]]:
    """Return the pools joined, to choose from; `HomeError` when there is none."""
    pools = [str(e.get("pool")) for e in home.entries(home.read())]
    if not pools:
        msg = "this runner serves no pool yet: Connect a runner, in a project's Settings, gives the command to join"
        raise HomeError(msg)
    return [Option(p, p) for p in pools]


def _joined(home: Home, pool: str | None) -> str:
    """Return the joined pool to configure: `pool`, the only one, or the one the person picks."""
    pools = [str(e.get("pool")) for e in home.entries(home.read())]
    if pool is not None:
        if pool in pools:
            return pool
        msg = f"this runner does not serve {pool}{'' if home.dev else ' (`fact runner status`)'}"
        raise HomeError(msg)
    options = _pool_options(home)
    if len(pools) == 1:
        return pools[0]
    if not prompts.interactive():
        msg = f"name the pool to change: {', '.join(pools)}"
        raise HomeError(msg)
    return PROMPTS().select("Which pool?", options, pools[0]) or pools[0]
