"""
`fact dev`: Temporal dev server, API, task sync service, worker and the UI's Vite dev server in one command.

Temporal, the API and the workers run detached, tracked in `<data_dir>/run/` (`fact.cli.processes`), so restarting
`fact dev` adopts them and touches no running work; `<data_dir>/fact-dev.lock` (`fact.cli.dev_lock`) refuses a second
`fact dev`. Pinned, it runs one worker per worker generation that should run (`fact.cli.generations`), and its own CLI
from the newest pin (`fact.cli.relaunch`), whose API serves that pin's built UI; from the source tree, one worker. The
`fact dev` a person starts (the launcher, when pinned) also runs the UI's Vite dev server from its own repository's
`web/` for as long as it runs (`fact.cli.web_dev`); the supervisor a launcher runs from a pin never does. That one also
asks for what is missing on this machine before anything starts (`fact.cli.dev_setup`). Its runner serves the pools
joined with `fact runner join --dev` (`fact.cli.dev_runner`).
"""

import os
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated

import typer
from fact.cli import drainage
from fact.cli.breaking import BreakingUpgrade
from fact.cli.console import FACT_LOG_NAME, fact_logger
from fact.cli.dev_commands import (
    TEMPORAL_UI_PORT,
    api_command,
    build_commands,
    plain_env,
    sync_command,
    temporal_endpoint,
    worker_command,
)
from fact.cli.dev_lock import LOCK_NAME, AlreadyRunningError, DevLock, record_pin
from fact.cli.dev_runner import DevRunner
from fact.cli.dev_setup import TEMPORAL_MISSING, find_temporal, set_up, with_temporal
from fact.cli.follow import Follower, On
from fact.cli.generations import Generations
from fact.cli.processes import RunDir
from fact.cli.relaunch import SelfRestart, launch
from fact.cli.sign_in import SignInLink
from fact.cli.supervisor import INTERRUPTED, Restarter, chain, port_open, run_all
from fact.cli.temporal_admin import NamespaceRetention
from fact.cli.use import PinError, current_pin, pin, venv_python
from fact.cli.web_dev import ui_dev_server, ui_url
from fact.core.local_auth import ensure_local_token
from fact.core.settings import REPO_ROOT, Settings, get_settings


def _pinned_or_exit(settings: Settings) -> Path:
    try:
        checkout = current_pin(settings)
    except PinError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    if not venv_python(checkout).exists():
        typer.echo(f"error: {venv_python(checkout)} is missing; run `fact use` again", err=True)
        raise typer.Exit(1)
    return checkout


def _follow_pin(settings: Settings, ref: str) -> Path:
    """Start on the current pin, whose generation is newest; pin `ref` if none (the follower upgrades from there)."""
    try:
        return current_pin(settings)
    except PinError:
        pass
    uv = shutil.which("uv")
    if uv is None:
        typer.echo("error: `uv` is not on PATH", err=True)
        raise typer.Exit(1)
    try:
        return pin(settings, ref, uv)
    except PinError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc


def _follower(  # noqa: PLR0913
    settings: Settings,
    ref: str,
    *,
    workers: Generations,
    breaking: BreakingUpgrade,
    source: Path,
    log: Callable[[str], None],
    on: On,
) -> Follower:
    uv = shutil.which("uv") or "uv"
    return Follower(settings, ref, uv=uv, workers=workers, breaking=breaking, log=log, repo=source, on=on)


def pin_ready(checkout: Path) -> bool:
    return (checkout / "pyproject.toml").is_file() and venv_python(checkout).exists()


def generations(settings: Settings, log: Callable[[str], None], runner: DevRunner | None = None) -> Generations:
    def in_use(versions: Sequence[drainage.Version]) -> drainage.InUseAnswer:
        if versions and not port_open(*temporal_endpoint(settings)):
            return drainage.CannotTell("Temporal is not up yet")  # ask at the next check
        return drainage.versions_in_use(settings, versions)

    return Generations(
        settings,
        worker_spec=lambda checkout, generation: worker_command(
            settings, checkout, generation, prepare=runner.prepare(generation) if runner is not None else None
        ),
        api_spec=lambda checkout: [api_command(settings, checkout), sync_command(settings, checkout)],
        in_use=in_use,
        ready=pin_ready,
        log=log,
    )


def run_dir(settings: Settings) -> RunDir:
    return RunDir(settings.data_dir / "run")


def _supervise(  # noqa: PLR0913
    settings: Settings,
    temporal_exe: str,
    follow: str | None,
    *,
    pinned: bool,
    on: On = "commit",
    source: Path = REPO_ROOT,
    launcher: int | None = None,
) -> int:
    """Supervise here; `source` is the factory source tree (`fact use` fetches there), `launcher` the launching pid."""
    if follow is not None:
        _follow_pin(settings, follow)
    checkout = _pinned_or_exit(settings) if pinned or follow is not None else None
    if checkout is not None:
        typer.echo(f"Running pinned {checkout.name} from {checkout}")
    built = f"UI (pinned build): {settings.api_url}  " if checkout is not None else ""
    typer.echo(f"{built}Temporal UI: http://localhost:{TEMPORAL_UI_PORT}  API: {settings.api_url}")
    width = len("fact")

    log = fact_logger("fact", width, run_dir(settings).path / FACT_LOG_NAME)

    retention = NamespaceRetention(settings, temporal_endpoint(settings), log)
    built_ui = [settings.api_url] if checkout is not None else []  # its cookie is the API host's, not Vite's
    sign_in = SignInLink(settings, log, origins=[ui_url(), *built_ui])
    runner = DevRunner(settings, log, source)
    if checkout is None:
        commands = build_commands(settings, temporal_exe, prepare_runner=runner.prepare(None))
        return run_all(commands, run_dir(settings), chain(retention, sign_in))
    workers = generations(settings, log, runner)
    initial = workers.initial(checkout, run_dir(settings))
    commands = build_commands(settings, temporal_exe, checkout, workers=initial)
    width = max(len(c.name) for c in commands)  # the supervisor's prefix width
    running = REPO_ROOT.name if launcher is not None else None  # a launched `fact dev` runs from its pin
    breaking = BreakingUpgrade(settings, workers=workers, log=log)  # resumes one a previous `fact dev` left
    restarters: list[Restarter] = [
        SelfRestart(settings, running=running, repo=source, log=log, launcher=launcher),
        retention,
        sign_in,
    ]
    if follow is not None:
        what = "its fact version" if on == "version" else "it"
        typer.echo(f"Following {follow}: a new generation each time {what} moves")
        follower = _follower(settings, follow, workers=workers, breaking=breaking, source=source, log=log, on=on)
        restarters.append(follower)
    return run_all(commands, run_dir(settings), chain(*restarters, breaking, workers), workers.exited)


def _locked(settings: Settings, body: Callable[[], int], *, pin: str | None = None, source: Path | None = None) -> int:
    """
    Run `body` holding the dev lock.

    `pin` is the pin this process runs from, kept by `fact cleanup` meanwhile; `source` the source tree it was started
    from (default: this one), which `fact runner join --dev` must run from.
    """
    lock = DevLock(settings.data_dir / LOCK_NAME, source=source or REPO_ROOT)
    try:
        lock.acquire()
    except AlreadyRunningError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    try:
        record_pin(settings.data_dir, pin)
        return body()
    finally:
        lock.release()


def _launch(settings: Settings, temporal_exe: str, follow: str | None, *, pinned: bool, on: On) -> int:
    """
    Run `fact dev` from the newest pin each time it asks (`fact.cli.relaunch`); supervise here for an older pin.

    The UI's Vite dev server runs here, from this repository, across those restarts.
    """
    if follow is not None:
        _follow_pin(settings, follow)
    _pinned_or_exit(settings)
    mode = ["--follow", follow] if follow is not None else ["--pinned"]
    if on == "version":  # only then: a pin from before `--on` follows every commit, and refuses the option
        mode += ["--on", on]
    hidden = ["--in-pin", "--source", str(REPO_ROOT), "--launcher", str(os.getpid())]

    def child_argv(checkout: Path) -> list[str]:
        return [str(venv_python(checkout)), "-m", "fact.cli.main", "dev", *mode, *hidden]

    def supervise() -> int:
        return _locked(settings, lambda: _supervise(settings, temporal_exe, follow, pinned=pinned, on=on))

    try:
        with ui_dev_server(settings, REPO_ROOT):
            return launch(settings, child_argv, with_temporal(plain_env(os.environ), temporal_exe), supervise)
    except PinError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc


def _trigger(on: str | None, follow: str | None) -> On:
    """Return what upgrades the follower (`--on`); exit when it is unknown or given without `--follow`."""
    if on is not None and follow is None:
        typer.echo("error: --on needs --follow", err=True)
        raise typer.Exit(1)
    if on not in (None, "commit", "version"):
        typer.echo(f"error: --on must be commit or version, not {on!r}", err=True)
        raise typer.Exit(1)
    return "version" if on == "version" else "commit"


def _launched_temporal() -> str:
    """Return the Temporal CLI the launcher found and put on the `PATH`: a pin's `fact dev` asks nothing."""
    if (exe := find_temporal()) is None:
        typer.echo(f"error: {TEMPORAL_MISSING}", err=True)
        raise typer.Exit(1)
    return exe


def _set_up(settings: Settings, *, configure: bool) -> str:
    """Ask for what `fact dev` lacks here (`fact.cli.dev_setup`) and return the Temporal CLI to start."""
    _locked(settings, lambda: 0)  # refuse at once while another one runs, before asking or pinning anything
    return set_up(settings, configure=configure)


def dev(  # noqa: PLR0913 (one parameter per CLI option)
    *,
    pinned: Annotated[
        bool, typer.Option("--pinned", help="Run the API and worker from the version pinned with `fact use`.")
    ] = False,
    follow: Annotated[
        str | None,
        typer.Option(
            "--follow",
            metavar="REF",
            help="Run pinned and add a worker generation each time REF moves (see --on). A project's .fact/ change needs none: the worker loads it.",
        ),
    ] = None,
    on: Annotated[
        str | None,
        typer.Option(
            "--on",
            metavar="commit|version",
            help="With --follow: upgrade on every new commit on REF (default) or only when its fact version changes.",
        ),
    ] = None,
    configure: Annotated[
        bool, typer.Option("--configure", help="Ask again about what this machine has set too, before starting.")
    ] = False,
    in_pin: Annotated[bool, typer.Option("--in-pin", hidden=True)] = False,
    source: Annotated[Path | None, typer.Option("--source", hidden=True)] = None,
    launcher: Annotated[int | None, typer.Option("--launcher", hidden=True)] = None,
) -> None:
    """
    Start Temporal, the API and the worker, or adopt those still running; keep them running.

    Ctrl-C stops all three, and so does `uv run fact shutdown`; open runs carry on at the next start. Killing `fact dev`
    leaves them running. At a terminal it first asks for what this machine lacks.
    """
    trigger = _trigger(on, follow)
    settings = get_settings()
    tree = source or REPO_ROOT
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    temporal_exe = _launched_temporal() if in_pin else _set_up(settings, configure=configure)
    ensure_local_token(settings)  # the local provider's: the API, the workers, the task sync and the CLI send it
    if (pinned or follow is not None) and not in_pin:
        code = _launch(settings, temporal_exe, follow, pinned=pinned, on=trigger)
    else:

        def body() -> int:
            def supervise() -> int:
                return _supervise(
                    settings, temporal_exe, follow, pinned=pinned, on=trigger, source=tree, launcher=launcher
                )

            if in_pin:  # its launcher runs the UI dev server
                return supervise()
            with ui_dev_server(settings, tree):
                return supervise()

        code = _locked(
            settings, body, pin=REPO_ROOT.name if in_pin else None, source=tree
        )  # `--in-pin` runs from its pin
    raise typer.Exit(0 if code == INTERRUPTED else code)
