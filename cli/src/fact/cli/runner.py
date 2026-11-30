"""
`fact runner`: run a runner in the foreground on this machine (`docs/spec/19-cloud.md`, Control and runners).

A runner runs everything that touches a workspace for its pool's runs: `python -m fact.worker --role runner`, with
this checkout's settings (`settings.api_url` and `temporal.address`), until Ctrl-C. `fact dev` starts one itself, so in
development you never type it; this is for another machine joining a pool. Its slots (`--slots`) default to the pool's
`max_concurrent_runs`, its machine id (`--machine-id`) to the host name.
"""

import subprocess
import sys
from typing import Annotated

import typer
from fact.core.settings import get_settings


def runner(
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
) -> None:
    """Run a runner in the foreground against `settings.api_url` and Temporal, until Ctrl-C."""
    settings = get_settings()
    argv = [sys.executable, "-m", "fact.worker", "--role", "runner"]
    for flag, value in (("--pool", pool), ("--slots", slots), ("--machine-id", machine_id)):
        if value is not None:
            argv += [flag, str(value)]
    typer.echo(f"fact runner: API {settings.api_url}, Temporal {settings.temporal.address} (Ctrl-C to stop)")
    raise typer.Exit(run_until_drained(argv))


def run_until_drained(argv: list[str]) -> int:
    """
    Run the runner and wait for it to exit, however many Ctrl-Cs arrive; return its exit code.

    The runner gets each Ctrl-C too (the terminal sends it to the whole process group) and drains its workers, so a
    running agent step ends `AGENT_INTERRUPTED`; `subprocess.call` would kill it a moment after the first one.
    """
    child = subprocess.Popen(argv)  # noqa: S603 - this interpreter, fixed arguments
    while True:
        try:
            return child.wait()
        except KeyboardInterrupt:
            continue  # the runner drains: keep waiting for it
