"""Read an SSE response event by event: httpx's ASGI transport buffers a response until it ends."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from typing import Any

from fact.core.local_auth import auth_headers
from fastapi import FastAPI

EVENT_TIMEOUT = 5.0


@dataclass
class Event:
    event: str = "message"
    data: str = ""
    id: str | None = None


@dataclass
class SseStream:
    status: int = 0
    _chunks: asyncio.Queue[bytes | None] = field(default_factory=asyncio.Queue)
    _buffer: str = ""
    task: asyncio.Task[None] | None = None

    async def next(self) -> Event:
        """Return the next event (comments and pings skipped); fails when the stream ends first."""
        while True:
            while "\r\n\r\n" not in self._buffer:
                chunk = await asyncio.wait_for(self._chunks.get(), EVENT_TIMEOUT)
                assert chunk is not None, "the stream ended"
                self._buffer += chunk.decode()
            block, self._buffer = self._buffer.split("\r\n\r\n", 1)
            if (event := _parse(block)) is not None:
                return event

    async def ended(self) -> bool:
        """Return True once the response finished and nothing but comments was left."""
        while (chunk := await asyncio.wait_for(self._chunks.get(), EVENT_TIMEOUT)) is not None:
            self._buffer += chunk.decode()
        return all(_parse(b) is None for b in self._buffer.split("\r\n\r\n") if b.strip())


def _parse(block: str) -> Event | None:
    event, data, seen = Event(), [], False
    for line in block.splitlines():
        name, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if name == "event":
            event.event, seen = value, True
        elif name == "data":
            data.append(value)
            seen = True
        elif name == "id":
            event.id = value
    event.data = "\n".join(data)
    return event if seen else None


@asynccontextmanager
async def open_stream(app: FastAPI, path: str, headers: dict[str, str] | None = None) -> AsyncIterator[SseStream]:
    """
    GET `path` from `app` and yield once the response started; disconnects on exit.

    Sent with the factory's own credential, which hears every hint its topics match, unless `headers` say otherwise (a
    person's cookie hears only their own projects: `test_access_listing`).
    """
    if headers is None:
        headers = auth_headers(app.state.settings)
    stream, started, gone = SseStream(), asyncio.Event(), asyncio.Event()
    target, _, query = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": target,
        "raw_path": target.encode(),
        "query_string": query.encode(),
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
        "server": ("test", 80),
        "client": ("test", 1),
        "root_path": "",
    }
    requested = False

    async def receive() -> dict[str, Any]:
        nonlocal requested
        if not requested:
            requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            stream.status = message["status"]
            started.set()
        elif message["type"] == "http.response.body":
            stream._chunks.put_nowait(message.get("body", b""))  # noqa: SLF001
            if not message.get("more_body", False):
                stream._chunks.put_nowait(None)  # noqa: SLF001

    stream.task = asyncio.create_task(app(scope, receive, send))
    await asyncio.wait_for(started.wait(), EVENT_TIMEOUT)
    try:
        yield stream
    finally:
        gone.set()
        with suppress(TimeoutError):
            await asyncio.wait_for(stream.task, EVENT_TIMEOUT)
