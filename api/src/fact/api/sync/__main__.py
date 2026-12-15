"""
`python -m fact.api.sync`: run one sync pass of the task mirror, within `--max-seconds`, then exit.

With a Sentry DSN, the pass checks in to the cron monitor `sync` at its start and its end (`in_progress`, then `ok` or
`error`, `fact.core.error_monitors`), and an exception escaping it is reported. With `posthog.api_key`, its sessions
send the product events of what it records (`fact.api.analytics`: runs ended, change sets merged), like the API's.
"""

import argparse
import asyncio
import sys

import httpx
from fact.api import analytics
from fact.api.auth import url_signer
from fact.api.events import Forwarder, session_class
from fact.api.sync.budget import Deadline
from fact.api.sync.run import SyncReport, sync_and_start
from fact.api.temporal import TemporalConnection
from fact.core.db import create_engine, database_url, session_factory
from fact.core.error_monitors import monitored_pass
from fact.core.error_reports import report_errors
from fact.core.github import GitHubAppConfigError
from fact.core.github import app as github_app
from fact.core.github.app import GitHubApp
from fact.core.held_secrets import held_from_settings
from fact.core.local_auth import auth_headers
from fact.core.logging import configure_logging, get_logger
from fact.core.request_ids import forward_request_id
from fact.core.s3_artifacts import open_store
from fact.core.settings import Settings, get_settings
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.datastructures import State
from structlog.stdlib import BoundLogger


def _args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m fact.api.sync", description=__doc__)
    parser.add_argument("--max-seconds", type=float, help="the pass's time box (default: task_sync.max_seconds)")
    return parser.parse_args(argv)


def _state(settings: Settings, engine: AsyncEngine, forwarder: Forwarder) -> State:
    """
    Build what `start_next` needs, as the API's `app.state` holds it.

    What the pass commits reaches the API's `/stream` through `forwarder`.
    """
    state = State()
    state.settings = settings
    state.sessions = session_factory(engine, session_class(forwarder, held_from_settings(settings)))
    state.artifacts = open_store(settings, url_signer(settings))
    state.temporal = TemporalConnection(settings)
    return state


async def run(max_seconds: float | None) -> int:
    """Run one pass, checked in to the `sync` monitor."""
    settings = get_settings()
    configure_logging(settings.env, settings.effective_log_level, gcp=settings.log_gcp)
    report_errors(settings)
    analytics.start(settings)  # the runs it records ended and the merges it records, to PostHog with a key only
    log = get_logger("fact.api.sync")
    try:
        async with monitored_pass():
            report = await one_pass(settings, max_seconds, log)
    finally:
        analytics.stop()  # what is queued goes out before the pass exits
    log.info(
        "task_sync_done",
        finished=report.finished,
        repos=[(c.repo, c.issues, c.not_modified) for c in report.changes],
        crawled=[(c.repo, c.pages, c.added) for c in report.crawled],
        hydrated=report.hydrated.read if report.hydrated else 0,
        gone=report.hydrated.gone if report.hydrated else [],
        closed_parents=report.closed_parents,
        held=report.held,
        resolved=report.resolved,
        held_notified=report.held_notified,
        pruned_deliveries=report.pruned_deliveries,
        reconciled=report.reconciled,
        access=len(report.access.resolved) if report.access else 0,
        started=report.started,
    )
    return 0


async def one_pass(settings: Settings, max_seconds: float | None, log: BoundLogger) -> SyncReport:
    """Run the pass: the mirror, then the runs' reconciliation and the starts."""
    app: GitHubApp | None
    try:
        app = github_app.shared_app(settings)
    except GitHubAppConfigError as exc:  # issues cannot be read; schedules still can
        log.warning("task_sync_without_github", error=str(exc))
        app = None
    engine = create_engine(database_url(settings))
    try:
        seconds = max_seconds or settings.task_sync.max_seconds
        async with (
            httpx.AsyncClient(
                base_url=settings.api_url,
                headers=auth_headers(settings),
                event_hooks={"request": [forward_request_id(settings.api_url)]},
            ) as client,
            Forwarder(client) as forwarder,
        ):
            return await sync_and_start(_state(settings, engine, forwarder), app, Deadline(seconds))
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    sys.exit(asyncio.run(run(_args(argv).max_seconds)))


if __name__ == "__main__":
    main()
