"""
The built UI (`web/dist`, which `fact use` builds in a pinned checkout), served for every path no route answers.

A path the UI routes itself (`/runs/<id>`) gets `index.html`, so a reload or a shared link opens the app there; a path
under `/api` never does, so an unknown API path still answers 404 JSON. `index.html` is sent with `Cache-Control:
no-cache`, so a reload after a deploy always asks for it again and gets the new bundles it names; so are the service
worker and the app manifest, whose names never change. `index.html` also carries the app's `Content-Security-Policy` (`APP_POLICY`). The bundles keep their headers, as their names change with their
content.
"""

from http import HTTPStatus
from pathlib import Path

from fact.core.settings import REPO_ROOT
from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

UI_DIST = REPO_ROOT / "web" / "dist"
INDEX = "index.html"
APP_POLICY = "frame-src 'self'"  # a page an agent shows in a chat cannot send its frame to another site
MANIFEST = "manifest.webmanifest"
ALWAYS_ASKED = frozenset({INDEX, MANIFEST, "sw.js"})  # the files whose names never change
API_PREFIX = "api"


class SinglePageApp(StaticFiles):
    """The files of the built UI, falling back to `index.html` for a path outside `/api` that names none."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await self._response(path, scope)
        name = Path(response.path).name if isinstance(response, FileResponse) else None
        if name in ALWAYS_ASKED:
            response.headers["Cache-Control"] = "no-cache"
        if name == INDEX:
            response.headers["Content-Security-Policy"] = APP_POLICY
        if name == MANIFEST:  # no system's list of types is sure to have it
            response.headers["Content-Type"] = "application/manifest+json"
        return response

    async def _response(self, path: str, scope: Scope) -> Response:
        if Path(path).parts[:1] == (API_PREFIX,):
            raise HTTPException(HTTPStatus.NOT_FOUND)
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != HTTPStatus.NOT_FOUND:
                raise
        except OSError:
            # A UI path no file can name: Windows refuses `:` in a file name (a task key, `gh:owner/repo#12`).
            pass
        return await super().get_response(INDEX, scope)


def serve_ui(app: FastAPI, dist: Path = UI_DIST) -> None:
    """
    Serve `dist` for what no route matches, when it holds a build; routes added later still come first.

    It is the router's default (its not-found handler) rather than a mount at `/`, which would shadow those routes.
    """
    if (dist / INDEX).is_file():
        app.router.default = SinglePageApp(directory=dist, html=True)
