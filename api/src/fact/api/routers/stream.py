"""
Server push over SSE: open pages learn about changes without polling (`11-ui-and-notifications.md`, Frontend tech).

- `GET /stream?topic=...`: change hints, `{type, id, project, run}` for each run, step, notification or project a
  write changed (`fact.api.events`), only those of the topics the client names (`events.Topic`: `project:<name>`,
  `run:<id>`, `home`, `notifications`), never every project's, and a person's only of their own projects
  (`fact.api.stream_access`, `docs/spec/19-cloud.md`, Auth). Clients refetch what
  they show; there are no event ids or replay, so a client that reconnects refetches everything.
  An anonymous visitor follows one public project (`project:<name>`, the `stream()` policy checks it), receives only
  its hints, and the stream ends at its next hint once the project is no longer public; at most
  `api.anonymous_stream_limit` such streams are open at once (429 past it).
- `GET /runs/{run}/stages/{stage}/attempts/{n}/output/{log|transcript|raw_transcript}/stream?offset=n`: a step's output
  text from byte `offset`, then each chunk as it is appended, and `end` once the step has ended and the file is
  complete. The transcript is fact's transcript events (`events.jsonl`), the raw transcript the harness's own output
  (`transcript.jsonl`). A write through the API wakes it (the local store's presigned uploads); with the S3 store the runner writes straight to
  storage, so it looks every second. The one path the UI reads output through: an anonymous visitor of a public project
  reads it too, every line scrubbed (`fact.core.secrets`), only whole lines sent (`19-cloud.md`, Auth: Views, not files).
- `GET /steps/{id}/output/{log|transcript|raw_transcript}/stream`: the same by step id, signed in only.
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
from fact.api.auth.access import Action, Principal, Viewer, can
from fact.api.auth.policy import project, service, stream
from fact.api.auth.resolvers import by_run, by_step
from fact.api.events import Broker, ChangeEvent, Topic
from fact.api.stream_access import AnonymousSlot, scope_of
from fact.core.artifacts import ArtifactStore, LocalArtifactStore, step_key
from fact.core.enums import StepStatus
from fact.core.models import Project, Step
from fact.core.secrets import Held, scrub
from fastapi import APIRouter, Header, HTTPException, Path, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sse_starlette import EventSourceResponse, ServerSentEvent
from starlette.background import BackgroundTask
from starlette.datastructures import State

router = APIRouter(prefix="/api/v1")

PING_SECONDS = 15  # a comment line, so proxies keep an idle stream open
CHUNK = 64 * 1024
STORAGE_POLL_SECONDS = 1.0  # how often a stream looks at a store the API does not see written (S3)
MAX_HELD_LINE = 1024 * 1024  # a scrubbed stream sends a line this long without its newline, scrubbed as one line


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
    for the shell's badge and desktop notifications on any page); no topic, or an unknown one, is refused (400).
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

    The step is the run's attempt `attempt` of stage `stage_id` (404 when the run has none). Signed in, the text is
    as stored; an anonymous visitor of a public project gets whole lines only, each scrubbed of the API's own secrets
    and known token shapes (best effort), the offsets still the stored file's bytes.
    """
    sessions: async_sessionmaker[AsyncSession] = request.app.state.sessions
    query = select(Step).where(Step.run_id == run_id, Step.stage_id == stage_id, Step.attempt == attempt)
    async with sessions() as session:
        step = await session.scalar(query)
    if step is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown step")
    viewer: Viewer = request.state.viewer
    held = request.app.state.held if viewer.principal is Principal.ANONYMOUS else None
    return _stream_output(request, step, name, last_event_id if last_event_id is not None else offset, held)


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
    return _stream_output(request, step, name, last_event_id if last_event_id is not None else offset, None)


def _stream_output(
    request: Request, step: Step, name: OutputName, start: int, held: Held | None
) -> EventSourceResponse:
    # Always the attempt's own key, never the stored ref: a row written before refs were checked could point anywhere.
    key = step_key(step.run_id, step.stage_id, step.attempt, FILE_NAMES[name])
    reader = _OutputReader(request.app.state, step.id, key, held)
    return EventSourceResponse(reader.events(start), ping=PING_SECONDS)


_SPACES = (b" ", b"\t", b"\r", b"\n")


def _last_space(data: bytes) -> int:
    return max(data.rfind(space) for space in _SPACES)


def _overlong_cut(held: bytes) -> int:
    """Where to cut an overlong line: after its last whitespace, else at its end, never inside a UTF-8 character."""
    if (space := _last_space(held)) >= 0:
        return space + 1
    lead = len(held) - 1
    while lead > 0 and held[lead] & 0xC0 == 0x80:  # noqa: PLR2004 - continuation bytes are 10xxxxxx
        lead -= 1
    width = 1 if held[lead] < 0xC0 else 2 if held[lead] < 0xE0 else 3 if held[lead] < 0xF0 else 4  # noqa: PLR2004
    return lead if lead > 0 and lead + width > len(held) else len(held)


class _OutputReader:
    """Follows one output file: sends what it holds past an offset, waits for appends, ends with the step."""

    def __init__(self, state: State, step_id: str, key: str, held: Held | None) -> None:
        self.broker: Broker = state.broker
        self.sessions: async_sessionmaker[AsyncSession] = state.sessions
        self.store: ArtifactStore = state.artifacts
        self.step_id, self.key = step_id, key
        # the API sees every write to the local store; S3 is written straight by the runner, so it is polled
        self.poll = None if isinstance(self.store, LocalArtifactStore) else STORAGE_POLL_SECONDS
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.position = 0  # bytes read; the decoder may hold the start of a character back
        # scrubbed (an anonymous reader, with the secrets the API holds): whole lines only, so the bytes after the
        # last newline wait here
        self.held_secrets, self.pending = held, b""

    async def events(self, start: int) -> AsyncIterator[ServerSentEvent]:
        # scrubbed, the first line is read whole: started inside a token, the scan would not know its shape
        self.position = start if self.held_secrets is None else await asyncio.to_thread(self._line_start, start)
        with self.broker.watch(self.key, self.step_id) as woken:
            while True:
                woken.clear()  # before looking, so a change while we look wakes the next wait
                ended = await self._ended()  # read before the file: a step ends after its final upload
                async for sent in self._new_output():
                    yield sent
                if ended:
                    if self.held_secrets is not None and self.pending:
                        yield await self._scrubbed(len(self.pending))
                    elif tail := self.decoder.decode(b"", final=True):
                        yield self._output(tail)
                    yield ServerSentEvent(data="{}", event="end")
                    return
                with contextlib.suppress(TimeoutError):  # every write through the API wakes it, the step's commit too
                    await asyncio.wait_for(woken.wait(), self.poll)

    async def _new_output(self) -> AsyncIterator[ServerSentEvent]:
        if await asyncio.to_thread(self.store.size, self.key) < self.position:  # emptied for a retried attempt
            self.position = 0
            self.decoder.reset()
            self.pending = b""
            yield ServerSentEvent(data='{"offset": 0}', event="reset")
        while data := await asyncio.to_thread(self.store.read, self.key, self.position, CHUNK):
            self.position += len(data)
            if self.held_secrets is not None:
                self.pending += data
                # up to the last newline (never inside a UTF-8 character), or an overlong line at its last space
                cut = self.pending.rfind(b"\n") + 1
                if not cut and len(self.pending) > MAX_HELD_LINE:
                    cut = _overlong_cut(self.pending)
                if cut:
                    yield await self._scrubbed(cut)
            elif text := self.decoder.decode(data):
                yield self._output(text)

    def _line_start(self, start: int) -> int:
        """
        Where a scrubbed read from `start` begins: the start of its line, so no token is read from its middle.

        That is the byte after the last newline before `start`; in an overlong line, which the stream cuts at
        whitespace, the byte after the last whitespace within `MAX_HELD_LINE` before `start` when there is one.
        Past the file's end it is `start` (an emptied file, which the reader resets).
        """
        if start > self.store.size(self.key):
            return start
        end, space = start, None
        while end > 0:
            begin = max(0, end - CHUNK)
            data = self.store.read(self.key, begin, end - begin)
            if (newline := data.rfind(b"\n")) >= 0:
                return begin + newline + 1
            if space is None and (found := _last_space(data)) >= 0 and start - (begin + found) <= MAX_HELD_LINE:
                space = begin + found + 1
            if space is not None and start - begin >= MAX_HELD_LINE:
                return space
            end = begin
        return 0

    def _output(self, text: str) -> ServerSentEvent:
        held, _ = self.decoder.getstate()
        return self._event(text, self.position - len(held))

    async def _scrubbed(self, cut: int) -> ServerSentEvent:
        """Send the first `cut` held bytes, scrubbed; the offset is the stored file's byte after them."""
        if self.held_secrets is None:
            msg = "only a scrubbed stream holds lines back"
            raise TypeError(msg)
        lines, self.pending = self.pending[:cut], self.pending[cut:]
        text = lines.decode("utf-8", errors="replace")
        scrubbed = await asyncio.to_thread(scrub, text, self.held_secrets)
        return self._event(scrubbed.text, self.position - len(self.pending))

    @staticmethod
    def _event(text: str, resume: int) -> ServerSentEvent:
        return ServerSentEvent(data=json.dumps({"offset": resume, "text": text}), event="output", id=str(resume))

    async def _ended(self) -> bool:
        async with self.sessions() as session:
            step = await session.get(Step, self.step_id)
        return step is None or step.status == StepStatus.FINISHED
