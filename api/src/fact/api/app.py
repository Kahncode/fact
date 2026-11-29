"""The FastAPI app."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fact.api.events import Broker, session_class
from fact.api.middleware import RequestIdMiddleware, unhandled_exception_handler
from fact.api.projects import sync_projects
from fact.api.routers import (
    artifacts,
    health,
    human,
    insights,
    notifications,
    onboarding,
    project_settings,
    project_tasks,
    project_tracker,
    projects,
    run_outputs,
    run_start,
    runs,
    scheduler,
    search,
    stream,
    tasks,
    usage,
    versions,
)
from fact.api.scheduler import SchedulerRuntime
from fact.api.temporal import TemporalConnection
from fact.api.ui import UI_DIST, serve_ui
from fact.api.usage_gate import UsageGate
from fact.api.versions import temporal_drainage
from fact.core import migrate
from fact.core.artifacts import LocalArtifactStore
from fact.core.db import create_engine, database_url, session_factory
from fact.core.logging import configure_logging
from fact.core.settings import Settings, get_settings
from fastapi import FastAPI


def create_app(settings: Settings | None = None, ui_dist: Path = UI_DIST) -> FastAPI:
    """Return the API, which also serves the built UI in `ui_dist` (`web/dist`) when there is one."""
    settings = settings or get_settings()
    configure_logging(settings.env, settings.effective_log_level, gcp=settings.log_gcp)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        url = database_url(settings)
        # upgrade() starts its own event loop, so it runs in a thread.
        await asyncio.to_thread(migrate.upgrade, url)
        engine = create_engine(url)
        app.state.settings = settings
        app.state.engine = engine
        app.state.broker = Broker()
        app.state.sessions = session_factory(engine, session_class(app.state.broker))
        app.state.artifacts = LocalArtifactStore(settings.artifacts_dir)
        app.state.temporal = TemporalConnection(settings)
        app.state.drainage = temporal_drainage(lambda: app.state.temporal)  # tests replace the connection
        app.state.scheduler = SchedulerRuntime(gate=UsageGate(settings.claude, sessions=app.state.sessions))
        try:
            await sync_projects(settings, app.state.sessions)
            yield
        finally:
            await engine.dispose()

    app = FastAPI(title="fact", lifespan=lifespan)
    app.add_middleware(RequestIdMiddleware)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    app.include_router(health.router)
    app.include_router(projects.router)
    app.include_router(project_settings.router)
    app.include_router(onboarding.router)
    app.include_router(run_start.router)
    app.include_router(runs.router)
    app.include_router(run_outputs.router)
    app.include_router(human.router)
    app.include_router(artifacts.router)
    app.include_router(notifications.router)
    app.include_router(scheduler.router)
    if settings.is_dev_environment():
        app.include_router(scheduler.dev_router)  # the on/off switch exists only in dev
    app.include_router(tasks.router)
    app.include_router(project_tasks.router)
    app.include_router(project_tracker.router)
    app.include_router(usage.router)
    app.include_router(versions.router)
    app.include_router(insights.router)
    app.include_router(search.router)
    app.include_router(stream.router)
    serve_ui(app, ui_dist)
    return app
