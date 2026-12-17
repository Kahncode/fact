"""
`fact cleanup`: remove what old versions and ended runs leave on disk, in Temporal and in Docker; safe at any time.

Old versions (`fact.cli.cleanup_pins`): the pins, Temporal versions and generation records of drained generations,
the `.trash-` folders an earlier cleanup could not delete, and the records of processes that have exited (only while
`fact dev` is not running: a running one owns its records). It asks the running Temporal or, while the factory is off,
one it starts itself (`fact.cli.cleanup_temporal`). The process logs nothing uses go too (`fact.cli.cleanup_logs`). Then
`git worktree prune` runs in the source tree, so the removed factory pins leave `git worktree list`. Ended runs (`fact.cli.retention`): the files of every run that has
ended; open runs are never touched. Their workspaces on this machine, and the chats' shared light containers nothing
uses (`fact.cli.light_cleanup`). In Docker (`fact.cli.sandbox_cleanup`), the containers and volumes
of those runs, the sandbox images no remaining project version names and the tools volumes (`fact-harness`,
betterleaks) of versions no remaining factory pin uses, and the repository cache volumes no container mounts and no
open run can use, and what interrupted runs of fact's own tests left (`fact.cli.sandbox_test_leftovers`).
`--older-than` is only a cutoff: it keeps the files, workspaces and sandboxes of runs that ended more recently.
`--dry-run` prints what it would do and changes nothing.
"""

import subprocess
from pathlib import Path
from typing import Annotated

import typer
from fact.cli import drainage, light_cleanup, sandbox_cleanup, sandbox_docker, sandbox_test_leftovers, temporal_admin
from fact.cli.cleanup_logs import clean_logs
from fact.cli.cleanup_pins import clean_versions
from fact.cli.cleanup_temporal import temporal_to_ask
from fact.cli.dev import run_dir
from fact.cli.dev_lock import LOCK_NAME, DevLock
from fact.cli.processes import RunDir
from fact.cli.removal import Report
from fact.cli.retention import clean_ended_runs, open_projects, parse_duration
from fact.core.process_records import find_process, recorded
from fact.core.settings import REPO_ROOT, Settings, get_settings


def prune_worktrees(repo: Path, report: Report) -> None:
    """Run `git worktree prune` in the source tree; a failure is printed, not fatal."""
    if report.dry_run:
        report.note(f"would run `git worktree prune` in {repo}")
        return
    try:
        result = subprocess.run(
            ["git", "worktree", "prune"],  # noqa: S607
            cwd=repo,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            text=True,
            check=False,
        )
    except OSError as exc:
        report.failures += 1
        report.note(f"could not run `git worktree prune` in {repo}: {exc}")
        return
    if result.returncode != 0:
        report.failures += 1
        report.note(f"`git worktree prune` failed in {repo}: {(result.stderr or result.stdout).strip()}")
        return
    report.note(f"ran `git worktree prune` in {repo}")


def clean_records(settings: Settings, runs: RunDir, report: Report) -> None:
    """Remove the records of exited processes, unless `fact dev` runs (it owns them, and acts on a removed one)."""
    if not runs.path.is_dir():
        return
    if DevLock(settings.data_dir / LOCK_NAME).held():
        report.keep("process records", "`fact dev` is running and keeps its own records")
        return
    for name, record in recorded(runs.path).items():
        if record is None or find_process(record) is None:
            report.remove(f"process record {name}", "its process has exited", lambda n=name: runs.remove(n))


def run_cleanup(
    settings: Settings,
    report: Report,
    older_than: str | None,
    repo: Path | None = None,
    docker: sandbox_docker.DockerCli | None = None,
) -> None:
    retention = parse_duration(older_than) if older_than is not None else None
    runs = run_dir(settings)
    with temporal_to_ask(settings, runs, report) as reached:
        clean_versions(
            settings,
            runs,
            report,
            in_use=lambda versions: drainage.versions_in_use(reached, versions),
            delete_versions=lambda versions: temporal_admin.delete_versions(reached, versions),
        )
    clean_records(settings, runs, report)
    clean_logs(settings, runs, report)
    prune_worktrees(repo or REPO_ROOT, report)
    ended = clean_ended_runs(settings, retention, report)
    docker = docker or sandbox_docker.default_docker()
    light_cleanup.clean_local_workspaces(settings, report, ended)
    light_cleanup.clean_light_containers(report, docker, ended)
    gone = ended | sandbox_test_leftovers.interrupted_runs(docker)
    sandbox_cleanup.clean_sandboxes(settings, report, docker, gone, lambda: open_projects(settings))
    sandbox_test_leftovers.clean_test_images(report, docker)


def cleanup(
    *,
    older_than: Annotated[
        str | None,
        typer.Option(
            "--older-than",
            metavar="DURATION",
            help="Only the files and sandboxes of runs that ended before this long ago, such as 30d (default: every ended run).",
        ),
    ] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Print what would be removed; change nothing.")] = False,
) -> None:
    """Remove drained versions (pins, Temporal versions, logs, images) and ended runs' files, workspaces and sandboxes."""
    report = Report(dry_run=dry_run)
    run_cleanup(get_settings(), report, older_than)
    if not report.removed:
        report.note("nothing to remove")
    if report.failures:
        raise typer.Exit(1)
