"""
`fact runner leave`, `status`, `start`, `stop`, `service` and `uninstall`: this machine's runner and its home.

The runner home (`fact.core.runner_home`: the platform's user data folder, `FACT_DATA_DIR` overriding it) holds
`fact.yaml` (`api.url`, the machine's `runner.slots` and `runner.pools`, each entry its pool, the variable holding its
token and how the runner runs it, never a token), `.env` (the tokens, `FACT_POOL_TOKEN_<n>`, and the secrets every pool shares) and
`pools/<project>.<pool>.env` (a pool's own, winning over `.env` for it alone). `join` and `configure` are `fact.cli.runner_join`'s;
`leave` revokes the token (`DELETE /api/v1/runner/token`) and removes the pool: a runner running reads the home
again within a second of a change (`fact.worker.runner_config.keep_reading`), so it needs no restart. `status` shows the service and reads the last heartbeat each runner process wrote
(`<data_dir>/run/heartbeats/`, `fact.worker.capacity`). `start`, `stop` and `service install|uninstall` work the
service, `stop` ending its workers (`fact.cli.runner_stop`) and telling the factory (`DELETE /api/v1/runner/heartbeat`); `uninstall` removes it, revokes every pool token of the home and deletes the home after asking. Each command
operates this machine alone (`docs/spec/ui.md`, The UI is the product). Never prints a token.
"""

import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer
from fact.cli.runner_home import Home, HomeError, use_home
from fact.cli.runner_home_pools import remove_pool, revoke_all, tell_stopped
from fact.cli.runner_home_status import pool_runs, runner_running, status_lines, wait_dropped, wait_stopped
from fact.cli.runner_service import SERVICE_LOG, Service, ServiceError
from fact.cli.runner_service_posix import LaunchAgent, SystemdService
from fact.cli.runner_service_windows import ScheduledTask
from fact.cli.runner_stop import end_orphaned_supervisor, stop_launcher, stop_workers
from fact.cli.runner_version import api_url, outdated
from fact.core.runner_home import runner_home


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


def leave(
    pool: Annotated[str, typer.Argument(help="The pool to leave, <project>/<pool>.")],
    *,
    force: Annotated[
        bool, typer.Option("--force", help="Leave even while the pool has runs going on: they fail.")
    ] = False,
) -> None:
    """
    Leave a pool: revoke its token and remove it from the runner home; a running runner drops it within seconds.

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
            typer.echo(f"Waiting for the runner to drop {pool}...")
            wait_dropped(home.folder, pool)

    try:
        revoked = remove_pool(home, pool, wait=wait)
    except HomeError as exc:
        raise _fail(exc) from None
    typer.echo(f"Left {pool}: its token is {'revoked' if revoked else 'no longer valid'}.")
    for line in status_lines(home):
        typer.echo(line)


def status() -> None:
    """Show the runner home: its service, each pool, connected or not, its slots and runs, and how its harnesses sign in."""
    home = Home(runner_home())
    for line in status_lines(home, service=SERVICE(home.folder).state()):
        typer.echo(line)
    if notice := outdated(api_url(home)):
        typer.echo(notice)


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
    home = Home(runner_home())
    service = _installed_service()
    try:
        stop_launcher(home.folder, service)
    except ServiceError as exc:
        raise _fail(exc) from None
    typer.echo("Stopped the runner's service.")
    if not wait_stopped(home.folder):
        typer.echo(f"A runner still runs on {home.folder}, started in a terminal: stop it there with Ctrl-C.")
        return
    _end_workers(home.folder)
    if tell_stopped(home):
        typer.echo("The factory shows it disconnected.")
    else:
        typer.echo("The factory did not answer: it shows it disconnected within 2 minutes.")


def _end_workers(folder: Path) -> None:
    """End the workers the stopped service leaves running (`fact.cli.runner_stop`); their runs go on at the next start."""
    if stopped := stop_workers(folder, lambda _line: None):
        typer.echo(f"Stopped its {len(stopped)} worker(s); their runs go on once it starts again.")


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
    folder = runner_home()
    service.uninstall()
    end_orphaned_supervisor(folder)
    typer.echo("Removed the runner's user service.")
    if wait_stopped(folder):
        _end_workers(folder)
    else:
        typer.echo(f"A runner still runs on {folder}, started in a terminal: stop it there with Ctrl-C.")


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
        end_orphaned_supervisor(home.folder)
        typer.echo("Stopped and removed the runner's user service.")
    if not wait_stopped(home.folder):
        typer.echo(
            f"error: a runner still runs on {home.folder} (in the foreground, or `fact dev`): stop it, then run "
            "`fact runner uninstall` again.",
            err=True,
        )
        raise typer.Exit(1)
    _end_workers(home.folder)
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
