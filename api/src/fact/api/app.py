"""The FastAPI app."""

import asyncio
from collections.abc import AsyncGenerator, Coroutine
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fact.api import analytics
from fact.api.auth import authenticator, mount, signing_secret, url_signer
from fact.api.breaking_upgrade import carry_out
from fact.api.chat_request_middleware import ChatActMiddleware
from fact.api.events import Broker, session_class
from fact.api.factory_versions import record_current
from fact.api.invitations.inviter import inviter
from fact.api.middleware import (
    NoStoreMiddleware,
    RequestIdMiddleware,
    RevokedPoolsMiddleware,
    unhandled_exception_handler,
)
from fact.api.projects import sync_registry
from fact.api.push.web_push import WebPush
from fact.api.quiet import QuietRepositories
from fact.api.routers import (
    admin_halt,
    agent_docs,
    api_tokens,
    artifacts,
    auth,
    benchmarks,
    breaking_upgrades,
    chat_choices,
    chat_prepare,
    chat_requests,
    chat_tokens,
    chat_uploads,
    chats,
    comparisons,
    conversation,
    experiment_runs,
    experiments,
    exposures,
    gate_chats,
    github_jobs,
    github_webhook,
    harness_pauses,
    health,
    human,
    improve_counts,
    inbox,
    insights,
    interactive,
    invitations,
    notification_inbox,
    notifications,
    onboarding,
    open_tasks,
    plan_endings,
    planning,
    planning_drafts,
    pool_pauses,
    pool_tokens,
    presigned,
    project_activity,
    project_catch_up,
    project_onboarding,
    project_settings,
    project_task_drop,
    project_task_labels,
    project_task_ready,
    project_task_sync,
    project_tasks,
    project_tracker,
    projects,
    push,
    reported_commands,
    repository_confirmations,
    repository_setup,
    results_chats,
    results_endings,
    route_holds,
    run_now,
    run_outputs,
    run_scores,
    run_slots,
    runner_bases,
    runner_configuration,
    runner_ended_runs,
    runner_github,
    runner_github_jobs,
    runner_heartbeat,
    runner_projects,
    runner_refusals,
    runner_results,
    runner_runs,
    runner_upgrade,
    runner_versions,
    runs,
    scheduler,
    scoring,
    search,
    session,
    started_tasks,
    stream,
    task_lists,
    tasks,
    temporal_tokens,
    version,
    versions,
)
from fact.api.temporal import TemporalConnection
from fact.api.temporal_jwt import jwt_signer
from fact.api.temporal_namespaces import register_active
from fact.api.ui import UI_DIST, serve_ui
from fact.api.versions import temporal_drainage
from fact.core import migrate
from fact.core.db import create_engine, database_url, session_factory
from fact.core.error_reports import report_errors
from fact.core.factory_sha import UNKNOWN, factory_sha
from fact.core.held_secrets import held_from_settings
from fact.core.logging import configure_logging
from fact.core.s3_artifacts import open_store
from fact.core.settings import Settings, get_settings
from fact.core.version import VERSION
from fastapi import FastAPI


@asynccontextmanager
async def background(work: Coroutine[None, None, None]) -> AsyncGenerator[None]:
    """Run `work` beside the block, canceled with it."""
    task = asyncio.create_task(work)
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def create_app(settings: Settings | None = None, ui_dist: Path = UI_DIST) -> FastAPI:
    """Return the API, which also serves the built UI in `ui_dist` (`web/dist`) when there is one."""
    settings = settings or get_settings()
    configure_logging(settings.env, settings.effective_log_level, gcp=settings.log_gcp)
    report_errors(settings)  # unhandled request exceptions and `error` lines to Sentry, with a DSN only
    analytics.start(settings)  # product events to PostHog, with `posthog.api_key` only

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        url = database_url(settings)
        # upgrade() starts its own event loop, so it runs in a thread.
        await asyncio.to_thread(migrate.upgrade, url)
        engine = create_engine(url)
        app.state.settings = settings
        app.state.engine = engine
        app.state.broker = Broker()
        app.state.held = held_from_settings(settings)  # scrubbed from what the API stores (`fact.api.scrubbing`)
        app.state.sessions = session_factory(engine, session_class(app.state.broker, app.state.held))
        app.state.quiet_repositories = QuietRepositories(app.state.sessions)  # whose webhooks are dropped
        app.state.auth = authenticator(settings, app.state.sessions)
        app.state.push = WebPush.of_secret(signing_secret(settings))  # None: nothing signs, so no device is notified
        app.state.inviter = inviter(settings)  # None: the factory cannot invite (`fact.api.routers.invitations`)
        app.state.artifacts = open_store(settings, url_signer(settings))
        app.state.temporal = TemporalConnection(settings)
        # Anonymous `/stream` connections open now: a plain count, as each request runs on this one event loop; a
        # restart loses it along with the connections it counted, so it changes nothing but the cap.
        app.state.anonymous_streams = 0
        app.state.temporal_jwt = jwt_signer(settings)  # runners' Temporal JWTs (`fact.api.temporal_jwt`)
        app.state.drainage = temporal_drainage(lambda: app.state.temporal)  # tests replace the connection
        app.state.factory_version = (sha := await asyncio.to_thread(factory_sha), VERSION)  # `GET /version`
        if sha != UNKNOWN:
            await record_current(app.state.sessions, sha, VERSION)
            await carry_out(app.state)  # a breaking upgrade to this version: it is in place now
        try:
            await sync_registry(settings, app.state.sessions)
            async with background(register_active(app.state)):  # beside the start: Temporal may be down
                yield
        finally:
            analytics.stop()  # what is queued goes out before the process ends
            await engine.dispose()

    # No FastAPI /docs or /openapi.json: every route is authenticated (`fact.api.auth`); the schema is `api/openapi.json`.
    app = FastAPI(title="fact", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(ChatActMiddleware)
    app.add_middleware(NoStoreMiddleware)
    app.add_middleware(RevokedPoolsMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    _mount_routers(app, settings)
    serve_ui(app, ui_dist)
    return app


def _mount_routers(app: FastAPI, settings: Settings) -> None:
    for module in (
        health,
        agent_docs,
        project_catch_up,
        projects,
        project_settings,
        repository_setup,
        repository_confirmations,
        onboarding,
        project_onboarding,
        run_now,
        route_holds,
        runs,
        run_slots,
        runner_configuration,
        run_outputs,
        run_scores,
        scoring,
        exposures,
        experiments,
        experiment_runs,
        benchmarks,
        comparisons,
        chat_uploads,
        conversation,
        human,
        interactive,
        artifacts,
        presigned,
        notifications,
        notification_inbox,
        inbox,
        scheduler,
        admin_halt,
    ):
        mount(app, module.router)
    if settings.is_dev_environment():
        mount(app, scheduler.dev_router)  # the on/off switch exists only in dev
    for module in (
        tasks,
        open_tasks,
        started_tasks,
        plan_endings,
        task_lists,
        project_tasks,
        project_task_ready,
        planning,
        planning_drafts,
        chats,
        chat_choices,
        gate_chats,
        results_chats,
        results_endings,
        reported_commands,
        chat_prepare,
        project_task_labels,
        project_task_drop,
        project_task_sync,
        project_tracker,
        pool_tokens,
        api_tokens,
        push,
        pool_pauses,
        harness_pauses,
        runner_heartbeat,
        runner_github,
        runner_github_jobs,
        runner_runs,
        chat_requests,
        chat_tokens,
        runner_results,
        runner_ended_runs,
        runner_versions,
        github_jobs,
        runner_projects,
        runner_refusals,
        runner_bases,
        temporal_tokens,
        version,
        runner_upgrade,
        breaking_upgrades,
        versions,
        insights,
        improve_counts,
        project_activity,
        search,
        stream,
        github_webhook,
        session,
        invitations,
    ):
        mount(app, module.router)
    if settings.is_dev_environment():
        mount(app, auth.router)  # the local provider's sign-in
