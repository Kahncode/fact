"""
Server push over SSE: open pages learn about changes without polling (`11-ui-and-notifications.md`, Frontend tech).

- `GET /stream?topic=...`: change hints, `{type, id, project, run}` for each run, step, notification or project a
  write changed (`fact.api.events`), only those of the topics the client names (`events.Topic`: `project:<name>`,
  `run:<id>`, `home`, `notifications`), never every project's (`docs/spec/19-cloud.md`, Auth). Clients refetch what
  they show; there are no event ids or replay, so a client that reconnects refetches everything.
- `GET /steps/{id}/output/{log|transcript}/stream?offset=n`: a step's output text from byte `offset`, then each chunk
  as it is appended, and `end` once the step has ended and the file is complete. A write through the API wakes it (the
  local store's presigned uploads); with the S3 store the runner writes straight to storage, so it looks every second.
- `POST /stream/events`: changes another process committed (the task sync pass, `events.Forwarder`), published here.
"""

import asyncio
import codecs
import contextlib
import json
from collections.abc import AsyncIterator
from enum import StrEnum
from typing import Annotated

from fact.api.auth import SERVICE, USER
from fact.api.auth.policy import project, service, signed_in
from fact.api.auth.resolvers import by_step
from fact.api.events import Broker, ChangeEvent, Topic
from fact.core.artifacts import ArtifactStore, LocalArtifactStore, step_key
from fact.core.enums import StepStatus
from fact.core.models import Step
from fastapi import APIRouter, Header, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sse_starlette import EventSourceResponse, ServerSentEvent

router = APIRouter(prefix="/api/v1")

PING_SECONDS = 15  # a comment line, so proxies keep an idle stream open
CHUNK = 64 * 1024
STORAGE_POLL_SECONDS = 1.0  # how often a stream looks at a store the API does not see written (S3)


class OutputName(StrEnum):
    """A step's output files: its log, and an agent step's transcript."""

    LOG = "log"
    TRANSCRIPT = "transcript"


FILE_NAMES = {OutputName.LOG: "output.log", OutputName.TRANSCRIPT: "transcript.jsonl"}


@router.get("/stream", dependencies=[USER, signed_in()], response_class=EventSourceResponse)
async def change_stream(
    request: Request,
    topic: Annotated[
        list[str] | None,
        Query(
            description="What the page shows, one or more: `project:<name>`, `run:<id>`, `home` or `notifications`.",
        ),
    ] = None,
) -> EventSourceResponse:
    """
    Change hints of the topics named, one `message` event per changed row: data `{"type", "id", "project", "run"}`.

    A topic is `project:<name>` (every hint of that project), `run:<id>` (that run and its steps), `home` (every
    project's hints: what Home, the Runs page and the global inbox show) or `notifications` (every notification,
    for the shell's badge and desktop notifications on any page); no topic, or an unknown one, is refused (400).
    Published after each write that commits the change; the client refetches. No ids and no replay: on reconnect
    the client refetches what it shows.
    """
    if not topic:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Name at least one topic: project:<name>, run:<id>, home or notifications"
        )
    topics = [Topic.parse(t) for t in topic]
    if unknown := [t for t, parsed in zip(topic, topics, strict=True) if parsed is None]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown topic: {', '.join(unknown)}")
    broker: Broker = request.app.state.broker
    # Subscribed before the response starts, so no write after it is missed.
    subscription = broker.subscribe(t for t in topics if t is not None)

    async def events() -> AsyncIterator[ServerSentEvent]:
        try:
            while (change := await subscription.queue.get()) is not None:  # None: it fell behind, reconnect
                yield ServerSentEvent(data=change.model_dump_json())
        finally:
            broker.unsubscribe(subscription)

    return EventSourceResponse(events(), ping=PING_SECONDS)


@router.post("/stream/events", dependencies=[SERVICE, service()], status_code=status.HTTP_204_NO_CONTENT)
async def publish_changes(changes: list[ChangeEvent], request: Request) -> None:
    """Publish changes another process committed (the task sync pass) on `/stream`, as if the API had made them."""
    broker: Broker = request.app.state.broker
    for change in changes:
        broker.publish(change)


@router.get(
    "/steps/{step_id}/output/{name}/stream",
    dependencies=[USER, project("read", by_step())],
    response_class=EventSourceResponse,
)
async def output_stream(
    step_id: str,
    name: OutputName,
    request: Request,
    offset: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[int | None, Header(ge=0)] = None,
) -> EventSourceResponse:
    """
    Stream a step's output text from byte `offset` (an EventSource's `Last-Event-ID` wins), then each appended chunk.

    Events: `output`, data `{"offset", "text"}` with `offset` (also the event id) the byte to resume from; `reset`
    when the file was emptied for a retried attempt (start again at 0); `end` once the step ended and the whole file
    was sent, after which the stream closes (the client closes its EventSource, or it would reconnect).
    """
    sessions: async_sessionmaker[AsyncSession] = request.app.state.sessions
    async with sessions() as session:
        step = await session.get(Step, step_id)
    if step is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown step: {step_id}")
    ref = step.log_ref if name == OutputName.LOG else step.transcript_ref
    key = ref or step_key(step.run_id, step.stage_id, step.attempt, FILE_NAMES[name])
    start = last_event_id if last_event_id is not None else offset
    reader = _OutputReader(request.app.state.broker, sessions, request.app.state.artifacts, step_id, key)
    return EventSourceResponse(reader.events(start), ping=PING_SECONDS)


class _OutputReader:
    """Follows one output file: sends what it holds past an offset, waits for appends, ends with the step."""

    def __init__(
        self,
        broker: Broker,
        sessions: async_sessionmaker[AsyncSession],
        store: ArtifactStore,
        step_id: str,
        key: str,
    ) -> None:
        self.broker, self.sessions, self.store, self.step_id, self.key = broker, sessions, store, step_id, key
        # the API sees every write to the local store; S3 is written straight by the runner, so it is polled
        self.poll = None if isinstance(store, LocalArtifactStore) else STORAGE_POLL_SECONDS
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.position = 0  # bytes read; the decoder may hold the start of a character back

    async def events(self, start: int) -> AsyncIterator[ServerSentEvent]:
        self.position = start
        with self.broker.watch(self.key, self.step_id) as woken:
            while True:
                woken.clear()  # before looking, so a change while we look wakes the next wait
                ended = await self._ended()  # read before the file: a step ends after its final upload
                async for sent in self._new_output():
                    yield sent
                if ended:
                    if tail := self.decoder.decode(b"", final=True):
                        yield self._output(tail)
                    yield ServerSentEvent(data="{}", event="end")
                    return
                with contextlib.suppress(TimeoutError):  # every write through the API wakes it, the step's commit too
                    await asyncio.wait_for(woken.wait(), self.poll)

    async def _new_output(self) -> AsyncIterator[ServerSentEvent]:
        if await asyncio.to_thread(self.store.size, self.key) < self.position:  # emptied for a retried attempt
            self.position = 0
            self.decoder.reset()
            yield ServerSentEvent(data='{"offset": 0}', event="reset")
        while data := await asyncio.to_thread(self.store.read, self.key, self.position, CHUNK):
            self.position += len(data)
            if text := self.decoder.decode(data):
                yield self._output(text)

    def _output(self, text: str) -> ServerSentEvent:
        held, _ = self.decoder.getstate()
        resume = self.position - len(held)
        return ServerSentEvent(data=json.dumps({"offset": resume, "text": text}), event="output", id=str(resume))

    async def _ended(self) -> bool:
        async with self.sessions() as session:
            step = await session.get(Step, self.step_id)
        return step is None or step.status == StepStatus.FINISHED
