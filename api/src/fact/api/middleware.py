"""Request-id, request-log, revoked-pools and no-store middleware, and the JSON exception handler."""

import asyncio
import re
import time
import uuid

from fact.api.auth.guard import REVOKED_POOLS
from fact.api.auth.public_reads import NO_STORE
from fact.api.body_capture import BodyCapture, mask_headers, mask_query
from fact.core.logging import get_logger
from fact.core.request_ids import REQUEST_ID_HEADER, REQUEST_ID_KEY
from fact.core.runner_auth import REVOKED_POOLS_HEADER
from fact.core.settings import AppEnv
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from structlog.contextvars import bound_contextvars

log = get_logger(__name__)

_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
_UNLOGGED_PATHS = frozenset({"/health", "/health/factory"})
# The runner's and the artifacts' byte paths (transcript and output uploads, presigned reads and writes, step output
# streams), and an open tab's repeated word of what it shows: thousands of requests a day that say nothing, so their line
# has no headers or bodies, at debug level.
_QUIET_PREFIXES = (
    "/api/v1/presigned/",
    "/api/v1/artifacts/",
    "/api/v1/artifact-urls",
    "/api/v1/artifact-writes",
    "/api/v1/runner/",
    "/api/v1/account/views/",  # each open tab says what it shows, twice a minute
)
_QUIET_PATH = re.compile(r"/api/v1/runs/[^/]+/stages/[^/]+/attempts/[^/]+/output/[^/]+/stream")


def is_quiet(path: str) -> bool:
    """Tell whether `path` is a runner or artifact byte path, logged at debug level without headers or bodies."""
    return path.startswith(_QUIET_PREFIXES) or _QUIET_PATH.fullmatch(path) is not None


def _request_id(headers: Headers) -> str:
    """Return the caller's `X-Request-ID` if it is short and plain, else a new id (the value ends up in logs)."""
    supplied = headers.get(REQUEST_ID_HEADER)
    return supplied if supplied and _VALID_REQUEST_ID.fullmatch(supplied) else str(uuid.uuid4())


class RequestIdMiddleware:
    """
    Pure ASGI middleware: binds `request_id` in structlog, sets the response header and logs one line per request.

    It wraps the whole app, so the id is also present on the 500 responses made by the exception handler. The log line
    has method, path, query and headers (secret-looking ones masked), status, `processing_time` (ms until the response's
    last body chunk was sent: what the client waited for) and `total_time` (ms until the app returned, background tasks
    included). JSON bodies up to 8 KiB are included with secret-looking keys masked; larger or non-JSON bodies are left
    out. A runner or artifact byte path (`is_quiet`) logs at debug level with neither headers nor bodies.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        request_id = _request_id(headers)
        scope.setdefault("state", {})["request_id"] = request_id
        quiet = is_quiet(scope["path"])
        status = 500  # what the client gets if the app raises before sending a response
        started = False
        responded: float | None = None  # when the response's last body chunk went out
        uncaptured = Headers()  # a capture on no content type captures nothing
        request_body = BodyCapture(uncaptured if quiet else headers)
        response_body = BodyCapture(uncaptured)

        async def receive_capturing() -> Message:
            message = await receive()
            if message["type"] == "http.request":
                request_body.add(message.get("body", b""))
            return message

        async def send_with_id(message: Message) -> None:
            nonlocal status, response_body, started, responded
            if message["type"] == "http.response.start":
                started = True
                status = message["status"]
                response_body = BodyCapture(uncaptured if quiet else Headers(raw=message["headers"]))
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            elif message["type"] == "http.response.body":
                response_body.add(message.get("body", b""))
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                responded = time.perf_counter()

        start = time.perf_counter()
        with bound_contextvars(**{REQUEST_ID_KEY: request_id}):
            try:
                await self.app(scope, receive_capturing, send_with_id)
            except asyncio.CancelledError:
                if not started:
                    status = 499  # the client went away before a response began
                raise
            finally:
                ended = time.perf_counter()
                timing = (start, responded or ended, ended)
                self._log_request(scope, headers, status, timing, (request_body, response_body))

    @staticmethod
    def _log_request(
        scope: Scope,
        headers: Headers,
        status: int,
        timing: tuple[float, float, float],
        bodies: tuple[BodyCapture, BodyCapture],
    ) -> None:
        if scope["path"] in _UNLOGGED_PATHS:
            return
        try:
            RequestIdMiddleware._emit(scope, headers, status, timing, bodies)
        except Exception:
            log.warning("request_log_failed", exc_info=True)  # logging must never fail a request

    @staticmethod
    def _emit(
        scope: Scope,
        headers: Headers,
        status: int,
        timing: tuple[float, float, float],
        bodies: tuple[BodyCapture, BodyCapture],
    ) -> None:
        start, responded, ended = timing
        request = {"method": scope["method"], "url": scope["path"], "query": mask_query(scope["query_string"])}
        response = {
            "status_code": status,
            "processing_time": int((responded - start) * 1000),
            "total_time": int((ended - start) * 1000),
        }
        if is_quiet(scope["path"]):
            log.debug("request_completed", http_request=request, http_response=response)
            return
        request_body, response_body = bodies
        log.info(
            "request_completed",
            http_request=request | {"headers": mask_headers(headers), "body": request_body.value()},
            http_response=response | {"body": response_body.value()},
        )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = request.scope.get("state", {}).get("request_id")
    # ServerErrorMiddleware sits outside RequestIdMiddleware: the contextvar is already unbound, so pass the id.
    log.error("unhandled_exception", path=request.url.path, request_id=request_id, exc_info=exc)
    settings = getattr(request.app.state, "settings", None)
    content = {"error": "internal_server_error", "request_id": request_id}
    if settings is not None and settings.env in (AppEnv.LOCAL, AppEnv.TEST):
        content["detail"] = f"{type(exc).__name__}: {exc}"
    return JSONResponse(
        status_code=500,
        content=content,
        headers={REQUEST_ID_HEADER: request_id} if request_id else None,
    )


class RevokedPoolsMiddleware:
    """
    Pure ASGI middleware: `X-Fact-Revoked-Pools` on the answer to a call that carried revoked pool tokens.

    It names their pools (`fact.api.auth.guard.REVOKED_POOLS` on the request's state), whatever the route answers, so
    the runner removes them from its home (`fact.worker.revoked_pools`).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})

        async def send_naming(message: Message) -> None:
            if message["type"] == "http.response.start" and (pools := state.get(REVOKED_POOLS)):
                MutableHeaders(scope=message)[REVOKED_POOLS_HEADER] = ",".join(sorted(pools))
            await send(message)

        await self.app(scope, receive, send_naming)


class NoStoreMiddleware:
    """
    Pure ASGI middleware: `Cache-Control: no-store` on every response about a public project (`access.md`, Auth).

    A project policy marks the request (`fact.api.auth.public_reads.NO_STORE` on its state) once it resolved a public
    project, so no browser or proxy keeps a copy that would outlive the project being made private again.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})

        async def send_no_store(message: Message) -> None:
            if message["type"] == "http.response.start" and state.get(NO_STORE):
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_no_store)
