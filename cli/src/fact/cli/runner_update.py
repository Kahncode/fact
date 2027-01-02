"""
`fact runner update`: install the factory's version of the `fact` command on this machine (`connecting-a-runner.md`).

The runner follows the API's version by itself (`fact.cli.version_venvs`); the `fact` a person types, and the thin
launcher the service runs, are the one `uv tool install` put there, and change only here. No command can replace itself
on Windows, where a running program's files are locked, so `update` installs the factory's version beside the runner's
others, stops the service's launcher and supervisor, never its workers (`fact.cli.runner_stop`), and has that version's
own `fact` do the rest (`--finish`): wait for this command to end, run `uv tool install`, start the service, whose
supervisor adopts the workers. Runs going on are not interrupted, so it never waits for them; when the swap fails, the
service starts again all the same.

It reads `fact.yaml` as plain YAML, never through `Settings`: a file this older `fact` cannot read is a reason to update.
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Annotated

import psutil
import typer
from fact.cli import runner_home_commands, version_venvs
from fact.cli.dev_commands import plain_env
from fact.cli.runner_home_status import wait_stopped
from fact.cli.runner_service import ServiceError
from fact.cli.runner_stop import stop_launcher
from fact.cli.runner_version import api_url, factory_version, own_commit
from fact.cli.use import PinError, venv_python
from fact.core.process_records import process_alive
from fact.core.runner_home import runner_home
from fact.core.runner_home_files import Home, HomeError
from fact.core.settings import Settings
from fact.core.settings_sections import UpgradeSettings

EXIT_WAIT_S = 60.0  # how long `--finish` waits for the command that started it to end
EXIT_POLL_S = 0.2
MARKER = Path("fact") / "cli" / "runner_update.py"  # a version holding this module takes `--finish`
FROM_CHECKOUT = (
    "this `fact` runs from a checkout: update it with git. `fact runner update` is for one installed with uv"
)


def install_command(repository: str, sha: str) -> list[str]:
    requirement = f"fact-cli @ git+{repository}@{sha}#subdirectory={version_venvs.PACKAGES['fact-cli']}"
    return ["uv", "tool", "install", "--force", requirement]


def _by_hand(repository: str, sha: str) -> str:
    *words, requirement = install_command(repository, sha)
    return f'{" ".join(words)} "{requirement}"'


def _repository(home: Home) -> str:
    return str((home.read().get("upgrade") or {}).get("repository") or UpgradeSettings().repository)


def _settings(home: Home) -> Settings:
    """Return what `version_venvs` reads of the settings, `fact.yaml` not validated."""
    return Settings.model_construct(data_dir=home.folder, upgrade=UpgradeSettings(repository=_repository(home)))


def _uv() -> str:
    if (uv := shutil.which("uv")) is None:
        msg = "`uv` is not on PATH"
        raise HomeError(msg)
    return uv


def update(
    *,
    finish: Annotated[str | None, typer.Option("--finish", hidden=True)] = None,
    start: Annotated[bool, typer.Option("--start", hidden=True)] = False,
) -> None:
    """Update this machine's `fact` command to the factory's version; the runner itself follows it without this."""
    home = Home(runner_home())
    try:
        if finish is not None:
            _finish(home, [int(pid) for pid in finish.split(",") if pid], start=start)
        else:
            _begin(home)
    except (HomeError, PinError, ServiceError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from None
    finally:
        if finish:  # Windows: the shell drew its prompt when the command that started this one ended, above this output
            typer.echo("Press Enter to get your prompt back.")


def _begin(home: Home) -> None:
    """Install the factory's version, stop the service's launcher, then hand over to that version's `fact`."""
    own = own_commit()
    if own is None:
        raise HomeError(FROM_CHECKOUT)
    api = api_url(home)
    if not api:
        msg = "this machine joined no factory yet: Connect a runner, in a project's Settings, gives the command to install"
        raise HomeError(msg)
    sha, version = factory_version(api)
    if sha == own:
        typer.echo(f"Up to date: {version}, {sha[:12]}.")
        return
    uv = _uv()
    typer.echo(f"Installing fact {version} ({sha[:12]})...")
    folder = version_venvs.install(_settings(home), sha, uv)  # before stopping anything: the swap alone is left
    if not any((site / MARKER).is_file() for site in version_venvs.site_packages(folder)):
        msg = f"fact {version} cannot finish the update itself. Run: {_by_hand(_repository(home), sha)}"
        raise HomeError(msg)
    was_running = _stop(home)
    try:
        _hand_over(folder, start=was_running)
    except HomeError, OSError:
        if was_running:
            runner_home_commands.SERVICE(home.folder).start()
        raise


def _stop(home: Home) -> bool:
    """Stop the service's launcher, its workers left running; return whether it ran. `HomeError` while a runner runs in a terminal."""
    service = runner_home_commands.SERVICE(home.folder)
    was_running = stop_launcher(home.folder, service)
    if was_running:
        typer.echo("Stopped the runner's service a moment; its workers and their runs go on.")
    if not wait_stopped(home.folder):
        if was_running:
            service.start()
        msg = f"a runner still runs on {home.folder}, started in a terminal: stop it there with Ctrl-C, then update"
        raise HomeError(msg)
    return was_running


def _hand_over(version: Path, *, start: bool) -> None:
    """
    Run the new version's `fact runner update --finish`: on Windows it outlives this command, whose files it replaces.

    It runs in the user's home: `python -m` imports from its working folder first, and the person may be in any.
    """
    windows = sys.platform == "win32"
    pids = ",".join(str(p) for p in own_pids()) if windows else ""
    argv = [str(venv_python(version)), "-m", "fact.cli.main", "runner", "update", "--finish", pids]
    argv += ["--start"] if start else []
    env = plain_env(os.environ)
    if windows:
        typer.echo("Finishing in this window: keep it open until it says the update is done.")
        subprocess.Popen(argv, cwd=Path.home(), env=env)  # noqa: S603 - an argument list, no shell
        return
    if subprocess.run(argv, cwd=Path.home(), env=env, check=False).returncode != 0:  # noqa: S603
        msg = "the update did not finish"
        raise HomeError(msg)


def own_pids() -> list[int]:
    """Return this process and its parents that are this `fact` too: uv's `fact.exe` and its venv's `python.exe`."""
    process = psutil.Process()
    found = [process.pid]
    for parent in process.parents():
        try:
            exe = Path(parent.exe())
        except psutil.Error:
            break
        if exe.name.lower() != "fact.exe" and not exe.is_relative_to(sys.prefix):
            break
        found.append(parent.pid)
    return found


def _wait_ended(pids: list[int], timeout_s: float = EXIT_WAIT_S) -> None:
    waited = []
    for pid in pids:
        try:
            waited.append(psutil.Process(pid))
        except psutil.NoSuchProcess:
            continue
    deadline = time.monotonic() + timeout_s
    while any(process_alive(p) for p in waited):
        if time.monotonic() >= deadline:
            msg = "the `fact runner update` that started this one did not end"
            raise HomeError(msg)
        time.sleep(EXIT_POLL_S)


def _finish(home: Home, pids: list[int], *, start: bool) -> None:
    """Replace the installed `fact` with this version's, once the one that started this has ended; start the service."""
    sha, repository = own_commit(), _repository(home)
    if sha is None:
        raise HomeError(FROM_CHECKOUT)
    try:
        _wait_ended(pids)
        argv = [_uv(), "--quiet", *install_command(repository, sha)[1:]]
        done = subprocess.run(argv, cwd=Path.home(), check=False)  # noqa: S603
        if done.returncode != 0:
            msg = f"`fact` is not updated. Run it by hand: {_by_hand(repository, sha)}"
            raise HomeError(msg)
    finally:
        if start:
            runner_home_commands.SERVICE(home.folder).start()
            typer.echo("Started the runner's service; its workers were not restarted.")
    typer.echo(f"Updated: `fact` is now at {sha[:12]}.")
