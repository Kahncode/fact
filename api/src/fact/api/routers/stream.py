"""
Server push over SSE: open pages learn about changes without polling (`docs/spec/ui.md`, Frontend tech).

- `GET /stream?topic=...`: change hints, `{type, id, project, run}` for each run, step, notification, project or task a
  write changed (`fact.api.events`), only those of the topics the client names (`events.Topic`: `project:<name>`,
  `run:<id>`, `home`, `notifications`), never every project's, and a person's only of their own projects
  (`fact.api.stream_access`, `docs/spec/access.md`, Auth). Clients refetch what
  they show; there are no event ids or replay, so a client that reconnects refetches everything.
  An anonymous visitor follows one public project (`project:<name>`, the `stream()` policy checks it), receives only
  its hints, and the stream ends at its next hint once the project is no longer public; at most
  `api.anonymous_stream_limit` such streams are open at once (429 past it).
- `GET /runs/{run}/stages/{stage}/attempts/{n}/output/{log|transcript|raw_transcript}/stream?offset=n`: a step's output
  text from byte `offset`, then each chunk as it is appended, and `end` once the step has ended and the file is
  complete. The transcript is fact's transcript events (`events.jsonl`), the raw transcript the harness's own output
  (`transcript.jsonl`). A write through the API wakes it (the local store's presigned uploads), and so does a runner
  saying it uploaded (`POST /artifact-writes`, after each live upload) and the step's own commits; it reads the store
  only then. With the S3 store the runner writes straight to storage, so it also looks every `STORAGE_POLL_SECONDS`,
  for a write whose notice was lost. The one path the UI reads output through: an
  anonymous visitor of a public project reads it too, the stored bytes as a member does, as the runner scrubbed them
  before uploading (`docs/spec/access.md`, Auth: Views, not files; Secrets are scrubbed on write).
- `GET /steps/{id}/output/{log|transcript|raw_transcript}/stream`: the same by step id, signed in only.
- `POST /stream/events`: changes another process committed (the task sync pass, `events.Forwarder`), published here.
"""

import asyncio
import codecs
import contextlib
import json
from collections.abc import AsyncIterator, Iterator
from enum import StrEnum
from typing import Annotated

from fact.api.auth import SERVICE, USER
from fact.api.auth.access import Action, Principal, Viewer, can
from fact.api.auth.policy import project, service, stream
from fact.api.auth.resolvers import by_run, by_step
from fact.api.events import Broker, ChangeEvent, Topic
from fact.api.stream_access import AnonymousSlot, scope_of
from fact.core.artifacts import ArtifactStat, ArtifactStore, LocalArtifactStore, step_key
from fact.core.enums import StepStatus
from fact.core.models import Project, Step
from fact.core.text_artifacts import ArtifactReplacedError, text_from
from fastapi import APIRouter, Header, HTTPException, Path, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sse_starlette import EventSourceResponse, ServerSentEvent
from starlette.background import BackgroundTask
from starlette.datastructures import State

router = APIRouter(prefix="/api/v1")

PING_SECONDS = 15  # a comment line, so proxies keep an idle stream open
STORAGE_POLL_SECONDS = 30.0  # how often a stream looks at S3 unwoken, for a write whose notice was lost


class OutputName(StrEnum):
    """
    A step's output files: its log and, for an agent step, its transcript and its raw transcript.

    The transcript is fact's transcript events (`fact.core.harness_protocol`), the same for every harness, which the
    UI renders; the raw transcript is the harness's native output, kept for debugging.
    """

    LOG = "log"
    TRANSCRIPT = "transcript"
    RAW_TRANSCRIPT = "raw_transcript"


FILE_NAMES = {
    OutputName.LOG: "output.log",
    OutputName.TRANSCRIPT: "events.jsonl",
    OutputName.RAW_TRANSCRIPT: "transcript.jsonl",
}


@router.get("/stream", dependencies=[USER, stream()], response_class=EventSourceResponse)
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
    for the shell's badge on any page); no topic, or an unknown one, is refused (400).
    Published after each write that commits the change; the client refetches. No ids and no replay: on reconnect
    the client refetches what it shows.

    Without signing in, name exactly one topic, `project:<name>` of a public project (else 401, or 404 for a private,
    internal or unknown one); the stream ends at the first hint after the project stops being public, and past
    `api.anonymous_stream_limit` anonymous streams open at once the next is refused (429).
    """
    if not topic:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Name at least one topic: project:<name>, run:<id>, home or notifications"
        )
    topics = [Topic.parse(t) for t in topic]
    if unknown := [t for t, parsed in zip(topic, topics, strict=True) if parsed is None]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown topic: {', '.join(unknown)}")
    viewer: Viewer = request.state.viewer
    anonymous = viewer.principal is Principal.ANONYMOUS
    sessions: async_sessionmaker[AsyncSession] = request.app.state.sessions
    async with sessions() as session:
        scope = await scope_of(session, viewer, [t for t in topics if t is not None])  # a person's: `listed`
    held = AnonymousSlot(request) if anonymous else None  # 429 past the cap
    broker: Broker = request.app.state.broker
    # Subscribed before the response starts, so no write after it is missed.
    subscription = broker.subscribe((t for t in topics if t is not None), scope)
    followed: Project | None = request.state.project if anonymous else None

    async def events() -> AsyncIterator[ServerSentEvent]:
        try:
            while (change := await subscription.queue.get()) is not None:  # None: it fell behind, reconnect
                if followed is not None and not await _still_readable(sessions, viewer, followed.id):
                    return  # made private (or deleted): an anonymous visitor reads nothing more of it
                yield ServerSentEvent(data=change.model_dump_json())
        finally:
            broker.unsubscribe(subscription)
            if held is not None:
                held.release()

    background = BackgroundTask(held.release) if held is not None else None
    return EventSourceResponse(events(), ping=PING_SECONDS, background=background)


async def _still_readable(sessions: async_sessionmaker[AsyncSession], viewer: Viewer, project_id: int) -> bool:
    async with sessions() as session:
        project = await session.get(Project, project_id)
    return project is not None and can(viewer, project, Action.READ)


@router.post("/stream/events", dependencies=[SERVICE, service()], status_code=status.HTTP_204_NO_CONTENT)
async def publish_changes(changes: list[ChangeEvent], request: Request) -> None:
    """Publish changes another process committed (the task sync pass) on `/stream`, as if the API had made them."""
    broker: Broker = request.app.state.broker
    for change in changes:
        broker.publish(change)


Offset = Annotated[int, Query(ge=0, description="The byte to start from")]
LastEventId = Annotated[int | None, Header(ge=0, description="An EventSource's resume point; wins over `offset`")]


@router.get(
    "/runs/{run_id}/stages/{stage_id}/attempts/{attempt}/output/{name}/stream",
    dependencies=[USER, project("read", by_run(), anonymous=True)],
    response_class=EventSourceResponse,
)
async def attempt_output_stream(  # noqa: PLR0913, PLR0917 - the attempt's path, the output and where to start
    run_id: str,
    stage_id: str,
    attempt: Annotated[int, Path(ge=1)],
    name: OutputName,
    request: Request,
    offset: Offset = 0,
    last_event_id: LastEventId = None,
) -> EventSourceResponse:
    """
    Stream a step attempt's output from byte `offset`, then each appended chunk, as the step route does.

    The output is its `log`, its `transcript` (fact's transcript events) or its `raw_transcript` (the harness's own).

    The step is the run's attempt `attempt` of stage `stage_id` (404 when the run has none). Signed in or an
    anonymous visitor of a public project, the text is as stored: the runner scrubbed it before uploading.
    """
    sessions: async_sessionmaker[AsyncSession] = request.app.state.sessions
    query = select(Step).where(Step.run_id == run_id, Step.stage_id == stage_id, Step.attempt == attempt)
    async with sessions() as session:
        step = await session.scalar(query)
    if step is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown step")
    return _stream_output(request, step, name, last_event_id if last_event_id is not None else offset)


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
    return _stream_output(request, step, name, last_event_id if last_event_id is not None else offset)


def _stream_output(request: Request, step: Step, name: OutputName, start: int) -> EventSourceResponse:
    # Always the attempt's own key, never the stored ref: a row written before refs were checked could point anywhere.
    key = step_key(step.run_id, step.stage_id, step.attempt, FILE_NAMES[name])
    reader = _OutputReader(request.app.state, step.id, key)
    return EventSourceResponse(reader.events(start), ping=PING_SECONDS)


def _next_piece(pieces: Iterator[bytes]) -> bytes:
    """Return the next piece, empty at the end."""
    return next(pieces, b"")


class _OutputReader:
    """Follows one output file: sends what it holds past an offset, waits for appends, ends with the step."""

    def __init__(self, state: State, step_id: str, key: str) -> None:
        self.broker: Broker = state.broker
        self.sessions: async_sessionmaker[AsyncSession] = state.sessions
        self.store: ArtifactStore = state.artifacts
        self.step_id, self.key = step_id, key
        # the API sees every write to the local store; of S3 it knows what runners say, and a notice can be lost
        self.poll = None if isinstance(self.store, LocalArtifactStore) else STORAGE_POLL_SECONDS
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.position = 0  # bytes of the text read; the decoder may hold the start of a character back
        self.sent: ArtifactStat | None = None  # the stored file whose whole text was sent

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
        """Send the text past `position`, whether the file is plain (live) or compressed (its final version)."""
        stat = await asyncio.to_thread(self.store.stat, self.key)
        if stat is not None and stat == self.sent:
            return
        try:
            start = 0
            pieces: Iterator[bytes] = iter(())  # an empty or missing file is not read
            if stat is not None and stat.size:
                start, pieces = await asyncio.to_thread(text_from, self.store, self.key, self.position)
            if start < self.position:  # it holds less than was sent: emptied for a retried attempt
                self.position = 0
                self.decoder.reset()
                yield ServerSentEvent(data='{"offset": 0}', event="reset")
            while data := await asyncio.to_thread(_next_piece, pieces):
                self.position += len(data)
                if text := self.decoder.decode(data):
                    yield self._output(text)
        except ArtifactReplacedError:  # written again since the look: that write wakes the next one
            return
        self.sent = stat

    def _output(self, text: str) -> ServerSentEvent:
        held, _ = self.decoder.getstate()
        return self._event(text, self.position - len(held))

    @staticmethod
    def _event(text: str, resume: int) -> ServerSentEvent:
        return ServerSentEvent(data=json.dumps({"offset": resume, "text": text}), event="output", id=str(resume))

    async def _ended(self) -> bool:
        async with self.sessions() as session:
            step = await session.get(Step, self.step_id)
        return step is None or step.status == StepStatus.FINISHED
