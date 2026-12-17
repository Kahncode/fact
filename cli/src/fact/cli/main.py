"""
The `fact` command: run the factory (`dev`, `use`, `runner`, `control`) and operate the machine it runs on.

Everything a person does with tasks and runs is in the UI over the API (`docs/spec/ui.md`, The UI is the product);
the CLI keeps only what works on the machine `fact dev` runs on: its processes, its data directory, its versions and the
dev scheduler switch.

Only `runner` is for a machine `fact-cli` was installed on with uv: the others need a checkout of fact, or are the
hosted control worker's, so `fact --help` lists them from a checkout alone. Hidden, they still run.
"""

from importlib.metadata import version
from typing import Annotated

import typer
from fact.cli import cleanup, dev, reset, runner, scheduler, shutdown, use, versions
from fact.core.settings import runs_from_checkout

INSTALLED = not runs_from_checkout()  # `fact-cli` installed with uv

app = typer.Typer(name="fact", no_args_is_help=True, help="fact: turn tasks into reviewed GitHub PRs.")
app.command("dev", hidden=INSTALLED)(dev.dev)
app.command("use", hidden=INSTALLED)(use.use)
app.add_typer(runner.app, name="runner")
app.command("control", hidden=INSTALLED)(runner.control)
app.command("shutdown", hidden=INSTALLED)(shutdown.shutdown)
app.command("cleanup", hidden=INSTALLED)(cleanup.cleanup)
app.command("reset", hidden=INSTALLED)(reset.reset)
app.command("versions", hidden=INSTALLED)(versions.versions)
app.add_typer(scheduler.app, name="scheduler", hidden=INSTALLED)


def _print_version(value: bool) -> None:  # noqa: FBT001
    if value:
        typer.echo(f"fact {version('fact-cli')}")
        raise typer.Exit


@app.callback()
def main(
    *,
    _version: Annotated[
        bool,
        typer.Option("--version", callback=_print_version, is_eager=True, help="Show the version and exit."),
    ] = False,
) -> None:
    """fact: turn tasks into reviewed GitHub PRs."""


if __name__ == "__main__":
    app()
