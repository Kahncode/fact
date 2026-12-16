"""
`fact runner join`, `leave`, `status`, `start`, `stop`, `service` and `uninstall`: this machine's runner and its home.

The runner home (`fact.core.runner_home`: the platform's user data folder, `FACT_DATA_DIR` overriding it) holds
`fact.yaml` (`api.url` and `runner.pools`, each entry its pool, slots, the variable holding its token and how the
runner runs it, never a token), `.env` (the tokens, `FACT_POOL_TOKEN_<n>`, and the secrets every pool shares) and
`pools/<project>.<pool>.env` (a pool's own, winning over `.env` for it alone). `join` adds a pool, after the API took
its token, `leave` revokes the token (`DELETE /api/v1/runner/token`) and removes it: a runner running reads the home
again every minute (`fact.worker.runner_config.read_again`), so neither needs a restart. With no runner running, `join`
installs the runner's user service when missing and starts it (`fact.cli.runner_service`; `--no-service`: the runner
in the foreground, `start_runner`). `status` shows the service and reads the last heartbeat each runner process wrote
(`<data_dir>/run/heartbeats/`, `fact.worker.capacity`). `start`, `stop` and `service install|uninstall` work the
service; `uninstall` removes it, revokes every pool token of the home and deletes the home after asking. Each command
operates this machine alone (`docs/spec/16-decisions.md`, The UI is the product). Never prints a token.
"""

import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer
from fact.cli.runner_home import Home, HomeError, use_home
from fact.cli.runner_home_pools import add_pool, remove_pool, revoke_all
from fact.cli.runner_home_status import pool_runs, runner_running, status_lines, wait_dropped, wait_stopped
from fact.cli.runner_service import SERVICE_LOG, Service, ServiceError
from fact.cli.runner_service_posix import LaunchAgent, SystemdService
from fact.cli.runner_service_windows import ScheduledTask
from fact.core.runner_home import pool_env_file, runner_home
from fact.core.runner_settings import RunType


def service_for(folder: Path, platform: str | None = None) -> Service:
    """Return this platform's user service for the runner of the home `folder`."""
    platform = platform or sys.platform
    if platform == "win32":
        return ScheduledTask(folder)
    if platform == "darwin":
        return LaunchAgent(folder)
    return SystemdService(folder)


SERVICE: Callable[[Path], Service] = service_for  # tests put a stand-in here


def start_runner(folder: Path) -> None:
    """Start the runner on the home in the foreground, until Ctrl-C (`join --no-service`)."""
    from fact.cli.runner import run_runner  # noqa: PLC0415 - `fact.cli.runner` mounts these commands

    use_home(folder)
    typer.echo("Starting the runner in the foreground (Ctrl-C to stop).")
    run_runner()


def start_service(folder: Path) -> None:
    """Install the runner's user service when missing, then start it (`join`)."""
    service = SERVICE(folder)
    if not service.installed():
        service.install()
        typer.echo(f"Installed the runner's user service, which starts it at sign-in: {service.definition}")
    service.start()
    typer.echo(f"Started the runner's service; its output is in {folder / SERVICE_LOG}.")


def _fail(exc: Exception) -> typer.Exit:
    typer.echo(f"error: {exc}", err=True)
    return typer.Exit(1)


def join(  # noqa: PLR0913 - its command-line options
    *,
    api: Annotated[str, typer.Option(help="The factory API's URL.")],
    pool: Annotated[str, typer.Option(help="The pool to join, <project>/<pool>.")],
    token: Annotated[str, typer.Option(help="The pool's token, from its project's Settings, Runners.")],
    run_type: Annotated[
        RunType | None, typer.Option("--type", help="How this machine runs the pool (default: docker).")
    ] = None,
    slots: Annotated[
        int | None, typer.Option(min=1, help="Runs of the pool at once on this machine (default 1).")
    ] = None,
    env_file: Annotated[
        Path | None, typer.Option(help="A file of secrets for this pool alone, copied to the pool's env file.")
    ] = None,
    no_service: Annotated[
        bool, typer.Option("--no-service", help="Run the runner in the foreground instead of as a user service.")
    ] = False,
) -> None:
    """
    Join a pool: add it to the runner home; a running runner takes it within a minute.

    Else the runner's user service is installed when missing and started (`--no-service`: the runner runs in the
    foreground, until Ctrl-C).
    """
    home = Home(runner_home())
    try:
        add_pool(home, api=api, pool=pool, token=token, run_type=run_type, slots=slots, env_file=env_file)
    except HomeError as exc:
        raise _fail(exc) from None
    running = runner_running(home.folder)
    typer.echo(f"Joined {pool}." + (" The runner takes it within a minute." if running else ""))
    for line in status_lines(home):
        typer.echo(line)
    typer.echo(
        f"Secrets: add those Connect a runner lists to {home.dotenv} (for this pool alone: "
        f"{pool_env_file(home.folder, pool)}). `fact runner status` names any still missing."
    )
    if running:
        return
    if no_service:
        start_runner(home.folder)
        return
    try:
        start_service(home.folder)
    except ServiceError as exc:
        typer.echo(
            f"error: {pool} is joined, but its runner is not running: {exc}\n"
            "Or run it in the foreground with `fact runner join ... --no-service`.",
            err=True,
        )
        raise typer.Exit(1) from None


def leave(
    pool: Annotated[str, typer.Argument(help="The pool to leave, <project>/<pool>.")],
    *,
    force: Annotated[
        bool, typer.Option("--force", help="Leave even while the pool has runs going on: they fail.")
    ] = False,
) -> None:
    """
    Leave a pool: revoke its token and remove it from the runner home; a running runner drops it within a minute.

    A run going on reaches the API with its pool's token, so revoking it fails the run: `leave` refuses while the
    pool has runs, unless `--force`.
    """
    home = Home(runner_home())
    if runs := pool_runs(home.folder, pool):
        listed = f"{len(runs)} run(s) going on ({', '.join(runs)})"
        if not force:
            typer.echo(
                f"error: {pool} has {listed}: leaving revokes the token they reach the API with, so they would fail. "
                "Wait for them to end (`fact runner status`), or pass --force to end them.",
                err=True,
            )
            raise typer.Exit(1)
        typer.echo(f"Leaving {pool} ends its {listed}.")

    def wait() -> None:
        if runner_running(home.folder):
            typer.echo(f"Waiting for the runner to drop {pool} (within a minute or two)...")
            wait_dropped(home.folder, pool)

    try:
        revoked = remove_pool(home, pool, wait=wait)
    except HomeError as exc:
        raise _fail(exc) from None
    typer.echo(f"Left {pool}: its token is {'revoked' if revoked else 'no longer valid'}.")
    for line in status_lines(home):
        typer.echo(line)


def status() -> None:
    """Show the runner home: its service, each pool, connected or not, its slots and runs, and the secrets it lacks."""
    home = Home(runner_home())
    for line in status_lines(home, service=SERVICE(home.folder).state()):
        typer.echo(line)


def _installed_service() -> Service:
    service = SERVICE(runner_home())
    if not service.installed():
        typer.echo("error: the runner's user service is not installed: `fact runner service install`", err=True)
        raise typer.Exit(1)
    return service


def start() -> None:
    """Start the runner's user service now."""
    service = _installed_service()
    try:
        service.start()
    except ServiceError as exc:
        raise _fail(exc) from None
    typer.echo("Started the runner's service.")


def stop() -> None:
    """Stop the runner's user service now; it starts again at the next sign-in (`fact runner service uninstall`: never)."""
    service = _installed_service()
    try:
        service.stop()
    except ServiceError as exc:
        raise _fail(exc) from None
    typer.echo("Stopped the runner's service.")


def service_install() -> None:
    """Install the runner's user service: it starts the runner at sign-in and again whenever it exits."""
    service = SERVICE(runner_home())
    try:
        service.install()
    except ServiceError as exc:
        raise _fail(exc) from None
    typer.echo(f"Installed the runner's user service: {service.definition}. `fact runner start` starts it now.")


def service_uninstall() -> None:
    """Stop the runner's user service and remove it; the runner home and its pools stay."""
    service = SERVICE(runner_home())
    if not service.installed():
        typer.echo("The runner's user service is not installed.")
        return
    service.uninstall()
    typer.echo("Removed the runner's user service.")


def uninstall(
    *,
    yes: Annotated[bool, typer.Option("--yes", help="Delete the runner home without asking.")] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Uninstall even while pools have runs going on: they fail.")
    ] = False,
) -> None:
    """
    Remove this machine's runner: stop and remove its service, revoke every pool token, delete the runner home.

    The home is deleted after asking; the last step, removing `fact` itself, is printed (a running program cannot
    delete itself on Windows).
    """
    home = Home(runner_home())
    entries = home.entries(home.read())
    runs = sorted({r for e in entries for r in pool_runs(home.folder, e.get("pool", ""))})
    if runs and not force:
        typer.echo(
            f"error: {len(runs)} run(s) going on ({', '.join(runs)}): revoking the tokens fails them. "
            "Wait for them to end (`fact runner status`), or pass --force to end them.",
            err=True,
        )
        raise typer.Exit(1)
    service = SERVICE(home.folder)
    if service.installed():
        service.uninstall()
        typer.echo("Stopped and removed the runner's user service.")
    if not wait_stopped(home.folder):
        typer.echo(
            f"error: a runner still runs on {home.folder} (in the foreground, or `fact dev`): stop it, then run "
            "`fact runner uninstall` again.",
            err=True,
        )
        raise typer.Exit(1)
    problems = revoke_all(home)
    for problem in problems:
        typer.echo(f"warning: {problem}; remove that runner in its project's Settings, Runners.", err=True)
    if home.folder.exists():
        if yes or typer.confirm(f"Delete the runner home {home.folder}, its settings, secrets and versions?"):
            shutil.rmtree(home.folder)
            typer.echo(f"Deleted {home.folder}.")
        else:
            typer.echo(f"Kept {home.folder}.")
    typer.echo("Last step, to remove fact itself: uv tool uninstall fact-cli")
