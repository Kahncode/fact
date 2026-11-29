"""The `fact` command: `dev` and `use` only; everything a person does is in the UI (developer operations: `fact.cli.ops`)."""

from importlib.metadata import version
from typing import Annotated

import typer
from fact.cli import dev, use

app = typer.Typer(name="fact", no_args_is_help=True, help="fact: turn tasks into reviewed GitHub PRs.")
app.command("dev")(dev.dev)
app.command("use")(use.use)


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
