"""
The route matrix's callers: each principal's headers, and one request sent straight to the app.

A request goes through ASGI by hand, as `sse_stream` does, so a stream answers its status without being read to its
end; an exception the app raises after its 500 is kept out of the test, as `raise_app_exceptions=False` does.
"""

import asyncio
import json
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus
from typing import Any
from urllib.parse import unquote

from fact.api.auth.resolvers import NOT_FOUND
from fact.api.auth.session import COOKIE
from fact.api.auth.webhook import SIGNATURE, signature
from fact.core.local_auth import auth_headers
from fact.core.pools import pool_key
from fact.core.runner_auth import POOL_TOKENS_HEADER
from route_matrix_seed import OTHER_POOL, POOL, PROJECTS, WEBHOOK_SECRET, Seeded

HOST = "localhost"
TIMEOUT = 5.0
EVENT_STREAM = "text/event-stream"


class Who(StrEnum):
    ANONYMOUS = "anonymous"
    WEBHOOK = "webhook"  # GitHub: a delivery signed with the App's webhook secret
    RUNNER_OTHER = "runner_other"  # a runner with a token of another project's pool (the factory's) alone
    RUNNER = "runner"  # a runner of the projects' pools, a token of each
    # people signed in (the session cookie, writes from the API's own origin), each with their role on all three
    # projects (`route_matrix_seed.PEOPLE`; none counts on the internal one)
    USER = "user"  # no role anywhere, not a factory admin
    VIEWER = "viewer"
    MEMBER = "member"
    ADMIN = "admin"
    FACTORY_ADMIN = "factory_admin"  # the factory admin flag, no role
    # people's API tokens (`route_matrix_seed.API_TOKENS`), sent as Bearer tokens, without an `Origin`
    TOKEN_READ = "token_read"  # noqa: S105 - the admin's Read token, with Admin
    TOKEN_MEMBER = "token_member"  # noqa: S105 - the admin's Read and write token, without Admin
    TOKEN_OPERATOR = "token_operator"  # noqa: S105 - the factory admin's Read and write token, without Admin
    TOKEN_FACTORY_ADMIN = "token_factory_admin"  # noqa: S105 - the factory admin's Read and write token, with Admin
    TOKEN_CHAT = "token_chat"  # noqa: S105 - the admin's token in a chat of the private project
    SERVICE = "service"  # the factory itself


PEOPLE = frozenset({Who.USER, Who.VIEWER, Who.MEMBER, Who.ADMIN, Who.FACTORY_ADMIN})
TOKENS = frozenset({Who.TOKEN_READ, Who.TOKEN_MEMBER, Who.TOKEN_OPERATOR, Who.TOKEN_FACTORY_ADMIN, Who.TOKEN_CHAT})


class Outcome(StrEnum):
    PASS = "pass"  # noqa: S105 - auth let it through, whatever the handler then answered
    UNAUTHORIZED = "401"
    FORBIDDEN = "403"
    NOT_FOUND = "404"  # the policy's: the project is hidden, unknown or not the path's


@dataclass(frozen=True)
class Reply:
    status: int
    body: str

    @property
    def outcome(self) -> Outcome:
        if self.status == HTTPStatus.UNAUTHORIZED:
            return Outcome.UNAUTHORIZED
        if self.status == HTTPStatus.FORBIDDEN:
            return Outcome.FORBIDDEN
        if self.status == HTTPStatus.NOT_FOUND and _detail(self.body) == NOT_FOUND:
            return Outcome.NOT_FOUND
        return Outcome.PASS


def _detail(body: str) -> object:
    with suppress(ValueError):
        found = json.loads(body)
        return found.get("detail") if isinstance(found, dict) else None
    return None


def headers_of(seeded: Seeded, who: Who, body: bytes) -> dict[str, str]:
    if who is Who.WEBHOOK:
        return {SIGNATURE: signature(WEBHOOK_SECRET, body), "X-GitHub-Event": "ping", "X-GitHub-Delivery": "matrix"}
    if who in {Who.RUNNER, Who.RUNNER_OTHER}:
        pools = [pool_key(name, POOL) for name in PROJECTS] if who is Who.RUNNER else [OTHER_POOL]
        first, *more = [seeded.tokens[pool] for pool in pools]
        headers = {"Authorization": f"Bearer {first}", "X-Fact-Machine-Id": "matrix"}
        return {**headers, POOL_TOKENS_HEADER: ",".join(more)}
    if who in PEOPLE:
        return {"Cookie": f"{COOKIE}={seeded.cookies[who]}", "Origin": f"http://{HOST}"}
    if who in TOKENS:
        return {"Authorization": f"Bearer {seeded.api_tokens[who]}"}
    if who is Who.SERVICE:
        return auth_headers(seeded.app.state.settings)
    return {}


async def send(  # noqa: PLR0913 - a request's parts
    seeded: Seeded, who: Who, method: str, url: str, body: bytes = b"{}", *, whole: bool = False
) -> Reply:
    """Send one request as `who`; a stream's body is read to its end only when `whole`, else only its status."""
    headers = {"host": HOST, "content-type": "application/json", **headers_of(seeded, who, body)}
    target, _, query = url.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": unquote(target),
        "raw_path": target.encode(),
        "query_string": query.encode(),
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "server": (HOST, 80),
        "client": ("test", 1),
        "root_path": "",
    }
    return await _exchange(seeded, scope, body, whole=whole)


async def _exchange(seeded: Seeded, scope: dict[str, Any], body: bytes, *, whole: bool) -> Reply:
    started, done, gone = asyncio.Event(), asyncio.Event(), asyncio.Event()
    status, chunks, streaming, requested = [0], [b""], [False], [False]

    async def receive() -> dict[str, Any]:
        if not requested[0]:
            requested[0] = True
            return {"type": "http.request", "body": body, "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send_message(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            status[0] = message["status"]
            streaming[0] = any(k == b"content-type" and EVENT_STREAM.encode() in v for k, v in message["headers"])
            started.set()
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                done.set()

    task = asyncio.create_task(_run(seeded, scope, receive, send_message))
    await asyncio.wait_for(started.wait(), TIMEOUT)
    if not streaming[0] or whole:
        await asyncio.wait_for(done.wait(), TIMEOUT)
    gone.set()
    await asyncio.wait_for(task, TIMEOUT)
    return Reply(status[0], b"".join(chunks).decode(errors="replace"))


async def _run(seeded: Seeded, scope: dict[str, Any], receive: Any, send_message: Any) -> None:  # noqa: ANN401
    with suppress(Exception):  # the app answered 500 first: the test reads that
        await seeded.app(scope, receive, send_message)
