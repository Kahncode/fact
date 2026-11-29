"""
`python -m fact.cli.ops`: the developer's factory operations, kept out of the `fact` command.

fact is a web app: what a person does happens in the UI, and `fact` keeps only `dev` and `use`
(`docs/spec/16-decisions.md`, The UI is the product). These commands operate the machine `fact dev` runs on (its
processes, its data directory, the dev scheduler switch) and have no page in the UI, which has no factory settings
page: `uv run python -m fact.cli.ops <command>`.
"""

import typer
from fact.cli import cleanup, reset, scheduler, shutdown, versions

app = typer.Typer(
    name="python -m fact.cli.ops",
    no_args_is_help=True,
    help="fact's developer operations: stop the factory, clean or wipe its data, its versions, the dev scheduler.",
)
app.command("shutdown")(shutdown.shutdown)
app.command("cleanup")(cleanup.cleanup)
app.command("reset")(reset.reset)
app.command("versions")(versions.versions)
app.add_typer(scheduler.app, name="scheduler")


if __name__ == "__main__":
    app()
