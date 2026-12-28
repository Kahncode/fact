"""
`fact runner`: run a runner in the foreground, following the API's version.

A runner runs its pools' projects: their workflows, their control activities and everything that touches a workspace
(`python -m fact.worker --role runner`), with this checkout's settings (`settings.api_url` and `temporal.address`)
until Ctrl-C (`docs/spec/project-isolation.md`, Control and runners). `fact dev` starts one itself.

It follows the API's version (`fact.cli.api_follow`): each version is its own worker generation, the API's version
newest and each older one with open runs until Temporal reports it drained (`fact.cli.generations`). Once the newest
serves the API's version it tells the API so, which stops its projects' runs past the drain limit and starts their
tasks again (`fact.cli.upgrade_served`).

An installed runner (`fact-cli` installed with uv, no checkout of fact) needs no checkout: each version it follows is a
venv of its own holding `fact-cli`, `fact-worker`, `fact-sdk` and `fact-core` at that SHA (`fact.cli.version_venvs`),
removed once drained. Its `fact` is a thin launcher: it runs `fact runner --in-version` from the current version's venv, which supervises and exits for its
launcher to start it again from each new version, adopting the workers (`fact.cli.relaunch`); before any version is
installed (or for one older than this) the launcher supervises itself. Every process it starts reads the launcher's
settings (`FACT_CONFIG`), and connects to the Temporal the API gives (`fact.cli.public_temporal`) unless those name one.
A `fact runner` run from a checkout of fact runs each version from a pin of that
checkout (`fact.cli.worker_pins`), and never clones.
`fact runner --no-follow` runs this checkout's runner instead, as one process. `fact runner --github-run <run id>` is a
GitHub runners job (`templates/fact-runner.yaml` of `fact.worker`): this checkout's runner serving that run alone until
it ends, with the credentials the job's OIDC token gets and nothing but the run id, step names and exit codes on its
output (`fact.worker.github_job_role`).

A runner serves one or more pools, each keyed `<project>/<pool>` with its own pool token: exactly `--pool`
(repeatable, each with its `--token`) and `runner.pools` in its settings, each run as its entry says; with none it says
so and exits (the factory's own credential is never a runner credential). The machine's slots
(`--slots`, else `runner.slots`) default to 1, its machine id (`--machine-id`) to the host name.

A runner on a machine outside the cloud joins with its pool tokens alone: `--api <url> --pool <project>/<pool> --token
<pool token>`, one `--token` per `--pool` in the same order (or `FACT_API__URL` and `runner.pools`, each entry naming
the `.env` variable holding its token). Every call it makes, the version follow included, carries the tokens and its
machine id (`fact.core.runner_auth`), and each pinned runner it starts gets the same API, pools and tokens.
"""

import os
import sys
from pathlib import Path
from typing import Annotated

import typer
from fact.cli import runner_home, runner_home_commands, runner_join, runner_service, runner_update
from fact.cli.runner_run import run_runner
from fact.core.runner_home import SERVICE_LOG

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
        int | None,
        typer.Option(
            min=1,
            help="Runs this machine takes at once, of any pool (default: `runner.slots`, else 1; given here, it stays until the runner stops).",
        ),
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


app.command("join")(runner_join.join)
app.command("configure")(runner_join.configure)
app.command("leave")(runner_home_commands.leave)
app.command("status")(runner_home_commands.status)
app.command("start")(runner_home_commands.start)
app.command("stop")(runner_home_commands.stop)
app.command("uninstall")(runner_home_commands.uninstall)
app.command("update")(runner_update.update)
service_app = typer.Typer(help="Install or remove the runner's user service (it starts at sign-in).")
service_app.command("install")(runner_home_commands.service_install)
service_app.command("uninstall")(runner_home_commands.service_uninstall)
app.add_typer(service_app, name="service")

SERVICE_LOG_MAX_BYTES = 10_000_000


def serve_home(folder: Path) -> None:
    """
    Make this process the user service's runner of the home `folder`: its settings, and its output in the service log.

    The service has no console (`pythonw.exe` on Windows), so stdout and stderr, and those of the processes it starts,
    go to `<home>/run/runner-service.log` (the previous one kept as `.log.1` once it passes 10 MB).
    """
    runner_home.use_home(folder)
    log = folder / SERVICE_LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    if log.is_file() and log.stat().st_size > SERVICE_LOG_MAX_BYTES:
        log.replace(log.with_name(f"{log.name}.1"))
    stream = log.open("a", encoding="utf-8", buffering=1)
    os.dup2(stream.fileno(), 1)
    os.dup2(stream.fileno(), 2)
    sys.stdout = sys.stderr = stream
