"""
A runner removes the workspace of each run that ended over `RETENTION` (7 days) ago: its folder, container and volume.

A run deletes its workspace at its end unless it failed or needs a person, whose workspace is kept for inspection
(`docs/spec/upgrades.md`, What a drained version leaves). The runner has no database: it asks the API about the runs it
holds a workspace of (`POST /api/v1/runner/ended-runs`, `fact.api.routers.runner_ended_runs`), which names those of its
own pools that ended, and when, by the API's clock. A run the answer does not name (open, unknown, another pool's) keeps
its workspace, as does every run while the API cannot be asked. The folder goes as `fact cleanup` removes it, its live
processes ended first (`fact.cli.light_cleanup`), and the container and volume by `fact cleanup`'s own rule
(`fact.cli.sandbox_cleanup.remove_runs`).
"""

import re
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta

import httpx
from fact.cli.light_cleanup import clean_local_workspaces
from fact.cli.removal import Report
from fact.cli.sandbox_cleanup import Found, remove_runs
from fact.cli.sandbox_docker import Container, DockerCli
from fact.core.api_paths import API_PREFIX
from fact.core.settings import Settings

RETENTION = timedelta(days=7)
ENDED_PATH = f"{API_PREFIX}/runner/ended-runs"
BATCH = 500  # the route's `MAX_RUNS`
_RUN_ID = re.compile(r"^[0-9a-f]{32}$")  # `fact.core.model_columns.new_id`: never a lock file or another folder
ASK_ERRORS = (httpx.HTTPError, ValueError, KeyError, TypeError)  # the API down or answering something else

# the ids of runs this runner holds a workspace of, to those that ended over `RETENTION` ago, each with why it goes
AskEnded = Callable[[list[str]], dict[str, str]]


def asker(http: httpx.Client, retention: timedelta = RETENTION) -> AskEnded:
    """Ask the API, in batches, which of the runs ended over `retention` ago, by its own clock."""

    def ask(run_ids: list[str]) -> dict[str, str]:
        ended: dict[str, str] = {}
        for start in range(0, len(run_ids), BATCH):
            response = http.post(ENDED_PATH, json={"run_ids": run_ids[start : start + BATCH]})
            response.raise_for_status()
            body = response.json()
            now = datetime.fromisoformat(body["now"])
            for run in body["runs"]:
                if now - datetime.fromisoformat(run["ended_at"]) >= retention:
                    ended[str(run["run_id"])] = f"run {run['run_id']} ended over {retention.days} days ago"
        return ended

    return ask


def held_runs(settings: Settings, found: Found | None) -> list[str]:
    """Return the runs this machine holds a workspace of: a folder of `workspaces_dir`, a container, a volume."""
    root = settings.workspaces_dir
    held = {p.name for p in root.iterdir() if p.is_dir()} if root.is_dir() else set()
    if found is not None:
        held |= {item.run_id or "" for item in (*found.containers, *found.volumes)}
    return sorted(run_id for run_id in held if _RUN_ID.match(run_id))


def clean_ended_workspaces(
    settings: Settings, report: Report, ask: AskEnded, docker: DockerCli, found: Found | None
) -> Iterable[Container]:
    """
    Remove the workspaces of the runs that ended over `RETENTION` ago; return the run containers left.

    `found`: what Docker holds, listed before; None while Docker cannot be asked, when only the folders go, and the
    containers and volumes at a later cleanup.
    """
    left = found.containers if found is not None else []
    if not (run_ids := held_runs(settings, found)):
        return left
    try:
        ended = ask(run_ids)
    except ASK_ERRORS as exc:
        report.note(f"cannot ask the API which runs ended ({exc}); their workspaces are kept until the next cleanup")
        return left
    clean_local_workspaces(settings, report, ended)
    return remove_runs(report, docker, found, ended.get) if found is not None else left
