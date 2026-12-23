"""
A step's output followed on S3: what each look asks the store for, as every request is billed and logged.

The store is a fake that counts; the test moves the event loop's clock ahead, so no wait is a real one.
"""

import asyncio
import json
from http import HTTPStatus

import pytest
from fact.api.routers.stream import STORAGE_POLL_SECONDS
from fastapi import FastAPI
from httpx import AsyncClient
from sse_stream import open_stream

T0 = "2026-01-01T00:00:00+00:00"
RUN = {"workflow_id": "wf-1", "project": "fact", "task_key": "M1-03", "workflow_type": "task"}
STEP = {"stage_id": "implement", "executor": "agent", "attempt": 1, "queued_at": T0, "started_at": T0}
FINISHED = {"status": "finished", "outcome": "passed", "ended_at": T0}


class CountingS3:
    """What an output stream uses of `S3ArtifactStore`: each call is one request, noted; a range past the end fails."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.requests: list[str | tuple[int, int]] = []  # "HEAD", or the range a GET asked for

    def size(self, key: str) -> int:
        self.requests.append("HEAD")
        return len(self.objects.get(key, b""))

    def read(self, key: str, offset: int, length: int) -> bytes:
        self.requests.append((offset, offset + length))
        held = self.objects.get(key, b"")
        assert offset + length <= len(held), "InvalidRange"
        return held[offset : offset + length]


class LoopClock:
    """The running loop's clock plus what the test advanced it by: its timers fire once that passed them."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        loop = asyncio.get_running_loop()
        real, self.ahead = loop.time, 0.0
        monkeypatch.setattr(loop, "time", lambda: real() + self.ahead)

    def advance(self, seconds: float) -> None:
        self.ahead += seconds


async def test_a_stream_on_s3_reads_the_store_only_when_woken_or_at_the_slow_poll_and_never_past_the_end(
    app: FastAPI, client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = (await client.post("/api/v1/run-records", json=RUN)).json()["id"]
    step = (await client.post(f"/api/v1/runs/{run}/steps", json=STEP)).json()["id"]
    key = f"runs/{run}/implement/1/output.log"
    store = app.state.artifacts = CountingS3()
    store.objects[key] = b"one\n"
    clock = LoopClock(monkeypatch)

    async def settle() -> None:
        """Let the loop run through requests that read the database, longer than a look of the stream takes."""
        for _ in range(3):
            assert (await client.get("/api/v1/notifications")).status_code == HTTPStatus.OK

    async with open_stream(app, f"/api/v1/steps/{step}/output/log/stream") as stream:
        assert json.loads((await stream.next()).data) == {"offset": 4, "text": "one\n"}

        await settle()
        clock.advance(STORAGE_POLL_SECONDS / 2)
        await settle()
        assert store.requests == ["HEAD", (0, 4)]  # nothing changed: nothing asked

        store.objects[key] += b"two\n"
        said = await client.post("/api/v1/artifact-writes", json={"key": key})
        assert said.json() == {"followed": True}
        assert json.loads((await stream.next()).data) == {"offset": 8, "text": "two\n"}
        await settle()
        assert store.requests[2:] == ["HEAD", (4, 8)]

        store.objects[key] += b"three\n"  # its notice was lost
        clock.advance(STORAGE_POLL_SECONDS)
        assert json.loads((await stream.next()).data) == {"offset": 14, "text": "three\n"}

        assert (await client.patch(f"/api/v1/steps/{step}", json=FINISHED)).status_code == HTTPStatus.OK
        assert (await stream.next()).event == "end"
    assert store.requests[4:] == ["HEAD", (8, 14), "HEAD"]
