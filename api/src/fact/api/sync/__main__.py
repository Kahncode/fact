"""`python -m fact.api.sync`: run one sync pass of the task mirror, within `--max-seconds`, then exit."""

import argparse
import asyncio
import sys

from fact.api.sync.budget import Deadline
from fact.api.sync.run import sync_pass
from fact.core.db import create_engine, database_url, session_factory
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.github.app import GitHubApp
from fact.core.logging import configure_logging, get_logger
from fact.core.settings import get_settings


def _args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m fact.api.sync", description=__doc__)
    parser.add_argument("--max-seconds", type=float, help="the pass's time box (default: task_sync.max_seconds)")
    return parser.parse_args(argv)


async def run(max_seconds: float | None) -> int:
    settings = get_settings()
    configure_logging(settings.env, settings.effective_log_level, gcp=settings.log_gcp)
    log = get_logger("fact.api.sync")
    app: GitHubApp | None
    try:
        app = github_app.shared_app(settings)
    except GitHubAppConfigError as exc:  # issues cannot be read; file tasks still can
        log.warning("task_sync_without_github", error=str(exc))
        app = None
    engine = create_engine(database_url(settings))
    try:
        seconds = max_seconds or settings.task_sync.max_seconds
        report = await sync_pass(settings, session_factory(engine), app, Deadline(seconds))
    finally:
        await engine.dispose()
    log.info(
        "task_sync_done",
        finished=report.finished,
        repos=[(c.repo, c.issues, c.not_modified) for c in report.changes],
        relations=report.relations.read if report.relations else 0,
        closed_parents=report.closed_parents,
        held=report.held,
    )
    return 0


def main(argv: list[str] | None = None) -> None:
    sys.exit(asyncio.run(run(_args(argv).max_seconds)))


if __name__ == "__main__":
    main()
