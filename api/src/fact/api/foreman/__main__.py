"""
`python -m fact.api.foreman`: the foreman, fact's always-on service, up until it is stopped (`fact.api.foreman.service`).

It gives each project a pass every `--interval-seconds` (default `foreman.interval_seconds`) within `--max-seconds`
(default `foreman.max_seconds`), a few at once, and the projects going live theirs at once. `--once` gives every
project that is not quiet one pass now, due or not, and exits (1 when another process was passing one): for tests and a
run by hand.

It stops on SIGTERM or SIGINT (SIGBREAK too on Windows) and, started by `fact dev`, once its stop file appears
(`fact.core.stop_file`). With a Sentry DSN, an exception is reported and passes are traced. With `posthog.api_key`, its sessions send the product events of what it records (`fact.api.analytics`: runs
ended, change sets merged), like the API's.
"""

import argparse
import asyncio
import signal
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
from fact.api import analytics
from fact.api.auth import url_signer
from fact.api.events import Forwarder, session_class
from fact.api.foreman.service import TRACED, Service, pass_all, serve
from fact.api.temporal import TemporalConnection
from fact.core.db import create_engine, database_url, session_factory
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
from fact.core.stop_file import stop_file_path, wait_for_stop_file
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.datastructures import State

_watches: set[asyncio.Task[None]] = set()  # keeps the stop file's watch referenced while it runs


def _args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m fact.api.foreman", description=__doc__)
    parser.add_argument("--max-seconds", type=float, help="a pass's time box (default: foreman.max_seconds)")
    parser.add_argument(
        "--interval-seconds",
        type=float,
        help="from a project's pass to its next (default: foreman.interval_seconds)",
    )
    parser.add_argument("--once", action="store_true", help="give every project one pass now and exit")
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


@asynccontextmanager
async def _service(settings: Settings, args: argparse.Namespace) -> AsyncGenerator[Service]:
    """Build the service on its own engine and its forwarder of change hints to the API."""
    log = get_logger("fact.api.foreman")
    app: GitHubApp | None
    try:
        app = github_app.shared_app(settings)
    except GitHubAppConfigError as exc:  # issues cannot be read; schedules still can
        log.warning("foreman_without_github", error=str(exc))
        app = None
    engine = create_engine(database_url(settings))
    try:
        async with (
            httpx.AsyncClient(
                base_url=settings.api_url,
                headers=auth_headers(settings),
                event_hooks={"request": [forward_request_id(settings.api_url)]},
            ) as client,
            Forwarder(client) as forwarder,
        ):
            interval = args.interval_seconds or settings.foreman.interval_seconds
            box = args.max_seconds or settings.foreman.max_seconds
            yield Service(_state(settings, engine, forwarder), app, interval, box, api=client)
    finally:
        await engine.dispose()


def _stop_on_signals(stop: asyncio.Event) -> None:
    """Set `stop` on SIGTERM, SIGINT and Windows' SIGBREAK, and once `fact dev`'s stop file appears."""
    loop = asyncio.get_running_loop()
    for name in ("SIGTERM", "SIGINT", "SIGBREAK"):
        if (number := getattr(signal, name, None)) is None:
            continue
        try:
            loop.add_signal_handler(number, stop.set)
        except NotImplementedError:  # Windows: a handler of its own, which wakes the loop
            signal.signal(number, lambda *_: loop.call_soon_threadsafe(stop.set))
    if (path := stop_file_path()) is not None:

        async def watch() -> None:
            await wait_for_stop_file(path)
            stop.set()

        _watches.add(loop.create_task(watch()))


async def run(args: argparse.Namespace) -> int:
    """Serve until stopped, or give every project one pass with `--once`."""
    settings = get_settings()
    configure_logging(settings.env, settings.effective_log_level, gcp=settings.log_gcp)
    report_errors(settings, only_trace=TRACED)
    analytics.start(settings)  # the runs it records ended and the merges it records, to PostHog with a key only
    try:
        async with _service(settings, args) as svc:
            if args.once:
                return 0 if await pass_all(svc) else 1
            _stop_on_signals(svc.stop)
            await serve(svc)
            return 0
    finally:
        analytics.stop()  # what is queued goes out before it exits


def main(argv: list[str] | None = None) -> None:
    sys.exit(asyncio.run(run(_args(argv))))


if __name__ == "__main__":
    main()
