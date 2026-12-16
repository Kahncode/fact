"""
The demo's server: the API and its UI over a fresh copy of a bundle, read only, with no secret and no outside call.

- **A fresh copy.** At start the bundle is copied into a temporary folder, the data folder the API runs on (its
  migrations included), so the bundle itself is never written; the copy goes when the server stops.
- **Its own settings.** The process reads only the settings written beside the copy (`FACT_ENV=production`, no
  Supabase, no GitHub App, no service token, no database URL, no Sentry or PostHog): every other `FACT_*` variable is
  dropped, so a preview on a developer's machine holds none of its secrets either. With no sign-in set up, no one can
  sign in, and the project, public, opens to everyone read only (`docs/spec/11-ui-and-notifications.md`, Public view).
- **Read only, before routing.** Every method but GET and HEAD gets 405 here, before the API sees it; `/` and `/login`
  redirect to the project.
- **Nothing outside.** Temporal is a stand-in that refuses every call (503, as an unreachable Temporal), GitHub is not
  configured (no App: nothing is asked of it), and the API runs no background loop: no task sync, scheduler pass or
  Inbox upkeep. The project's problems (`GET /projects/{project}/problems`) are read from live state, which a snapshot
  has none of (no runner connects to it), so the demo answers them empty.
- **Frozen clock.** `fact.core.clock` is frozen at the manifest's moment, and `GET /api/v1/version` names the project and
  the moment (`demo`), from which the UI takes its own now.
"""

import asyncio
import json
import os
import re
import shutil
import tempfile
from contextlib import AbstractAsyncContextManager
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml
from fact.api.app import create_app
from fact.api.demo.bundle import HOME, Manifest, read_manifest
from fact.api.demo.copy import prepare_copy
from fact.api.factory_versions import DemoOut
from fact.api.ui import UI_DIST
from fact.core import clock
from fact.core.settings import CONFIG_VAR, ENV_PREFIX, ENV_VAR, AppEnv, Settings, reset_settings
from fastapi import FastAPI
from starlette.types import Receive, Scope, Send

READ_METHODS = frozenset({"GET", "HEAD"})
REDIRECTED = frozenset({"/", "/login"})
READ_ONLY = "This demo is a static snapshot: read only."
KEPT_VARIABLES = frozenset({"FACT_FACTORY_SHA"})  # the image's commit, for `GET /version`: not a secret
UNREACHABLE_TEMPORAL = "the demo calls no Temporal"
PROBLEMS = re.compile(r"^/api/v1/projects/[^/]+/problems/?$")


class OfflineTemporal:
    """Stands in for `fact.api.temporal.TemporalConnection`: every client asked for is refused, as Temporal down."""

    address = "nowhere (the demo)"

    async def client(self, namespace: str | None = None) -> Any:  # noqa: ANN401, ARG002 - never returns
        raise RuntimeError(UNREACHABLE_TEMPORAL)


def isolate_settings(work: Path, data_dir: Path) -> Settings:
    """
    Write the demo's settings in `work` and make them the process's, dropping every other `FACT_*` variable.

    They name the data folder and nothing else: in `production`, without the overlay of `fact.yaml` (`FACT_CONFIG`
    points at the file written here, which has none beside it), so no secret is read from anywhere.
    """
    config = work / "fact.yaml"
    config.write_text(yaml.safe_dump({"data_dir": data_dir.as_posix(), "projects": []}), encoding="utf-8")
    for name in [n for n in os.environ if n.upper().startswith(ENV_PREFIX) and n.upper() not in KEPT_VARIABLES]:
        del os.environ[name]
    os.environ[CONFIG_VAR] = str(config)
    os.environ[ENV_VAR] = AppEnv.PRODUCTION.value
    reset_settings()
    return Settings()


class DemoServer:
    """The ASGI app the demo serves: refuses writes, redirects `/` and `/login`, and runs the API on a copy."""

    def __init__(self, bundle: Path, ui_dist: Path = UI_DIST) -> None:
        self.manifest: Manifest = read_manifest(bundle)
        self._bundle, self._ui_dist = bundle, ui_dist
        self._work: tempfile.TemporaryDirectory[str] | None = None
        self._app: FastAPI | None = None
        self._lifespan: AbstractAsyncContextManager[None] | None = None

    @property
    def project_path(self) -> str:
        return f"/projects/{quote(self.manifest.project, safe='')}"

    async def start(self) -> None:
        """Copy the bundle, start the API on the copy, and freeze the clock at the snapshot's moment."""
        self._work = tempfile.TemporaryDirectory(prefix="fact-demo-", ignore_cleanup_errors=True)
        work = Path(self._work.name)
        data = work / "data"
        await asyncio.to_thread(shutil.copytree, self._bundle, data)
        await asyncio.to_thread(prepare_copy, data, self.manifest.project, data / HOME)
        settings = isolate_settings(work, data)
        clock.freeze(self.manifest.at)
        app = create_app(settings, self._ui_dist)
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        app.state.temporal = OfflineTemporal()
        app.state.demo = DemoOut(project=self.manifest.project, now=self.manifest.at)
        self._app, self._lifespan = app, lifespan

    async def stop(self) -> None:
        if self._lifespan is not None:
            await self._lifespan.__aexit__(None, None, None)
        self._app, self._lifespan = None, None
        clock.freeze(None)
        if self._work is not None:
            self._work.cleanup()
            self._work = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._serve_lifespan(receive, send)
            return
        if scope["type"] != "http":  # no websocket route exists: none is opened
            return
        method, path = scope["method"], scope["path"]
        if method not in READ_METHODS:
            body = json.dumps({"detail": READ_ONLY}).encode()
            await _respond(send, HTTPStatus.METHOD_NOT_ALLOWED, body, [(b"allow", b"GET, HEAD")])
            return
        if path in REDIRECTED:
            await _respond(send, HTTPStatus.TEMPORARY_REDIRECT, b"", [(b"location", self.project_path.encode())])
            return
        if PROBLEMS.match(path):
            await _respond(send, HTTPStatus.OK, b"[]", [])
            return
        if self._app is None:
            msg = "the demo's API has not started"
            raise RuntimeError(msg)
        await self._app(scope, receive, send)

    async def _serve_lifespan(self, receive: Receive, send: Send) -> None:
        await receive()  # lifespan.startup
        try:
            await self.start()
        except Exception as exc:
            await send({"type": "lifespan.startup.failed", "message": repr(exc)})
            raise
        await send({"type": "lifespan.startup.complete"})
        await receive()  # lifespan.shutdown
        await self.stop()
        await send({"type": "lifespan.shutdown.complete"})


async def _respond(send: Send, status: HTTPStatus, body: bytes, headers: list[tuple[bytes, bytes]]) -> None:
    content = [(b"content-type", b"application/json")] if body else []
    await send({"type": "http.response.start", "status": status, "headers": [*content, *headers]})
    await send({"type": "http.response.body", "body": body})
