"""
Run a harness command for one agent step: its raw output to the transcript, its events followed, its progress reported.

The command runs through `Runner.exec` in the run's sandbox (in the run's container on `docker`); canceling the run
kills its process tree there. Its stdout is the agent's raw output, written line by line to the step's
`transcript.jsonl`; its stderr goes to the step's log. Every line it stores is scrubbed of the secrets the step
holds, the runner's and the command's (`StepContext.held_now`). While it runs, its events file is read every
`FOLLOW_INTERVAL_S` and mirrored to the step's `events.jsonl` (both sent live with the log), and the events give the
heartbeats their progress: the turns so far and the session id, which a worker that dies hands to the next attempt
(`fact.sdk.sessions`). The text deltas of a poll (`text_delta`, the agent's text as it is written) go as one line, so
the live file grows by a line per poll and not per token. That line is scrubbed as part of the text written so far,
not alone: an end of it that could begin a held secret (the step's or the runner's) waits for the next deltas, up to
the `message` or `tool_call` that ends the text or the command's end, so a secret written across two polls is scrubbed
whole (`fact.core.secrets.scrub_held_head`). Each complete `message` repeats its text whole, so the stored
`events.jsonl` keeps none of the deltas: once the command ended, the file is written again without them (a
reader following it live sees it shrink and reads it again from its start).

An interactive turn (a step with a person's message) follows faster: every `INTERACTIVE_FOLLOW_INTERVAL_S`, and each
poll that wrote lines pushes the events file to the API at once (`StepContext.push`), not on the live upload's next
tick, so a person reads the reply as it is written, a batch about every 100 ms. Its step logs how long the first text
delta took from the harness to the API (`fact.worker.turn_timing`).
"""

import asyncio
import contextlib
from collections.abc import Mapping, Sequence
from typing import IO

from fact.core.gates import SessionPhase
from fact.core.harness_commands import AgentCommand, CommandsEvent
from fact.core.harness_protocol import (
    HarnessEvent,
    HarnessResult,
    MessageEvent,
    ProgressEvent,
    SessionEvent,
    TextDeltaEvent,
    ToolCallEvent,
    UsageEvent,
    event_line,
    parse_event,
)
from fact.core.secrets import scrub_held, scrub_held_head
from fact.core.turn_timings import TurnTimings
from fact.core.types import Usage, WorkspaceHandle
from fact.worker.harness_files import EventsFollower, read_result
from fact.worker.heartbeats import beat_now, report
from fact.worker.reporting import EVENTS_NAME, TRANSCRIPT_NAME, StepContext
from fact.worker.runners import ExecExit, Runner, RunnerError
from fact.worker.step_limits import STOP_GRACE_S
from fact.worker.turn_timing import TurnTiming
from pydantic import ValidationError

FOLLOW_INTERVAL_S = 2.0
INTERACTIVE_FOLLOW_INTERVAL_S = 0.1  # an interactive turn's: its reply reaches the person as it is written
STDERR_TAIL = 4096
AGENT_WRITTEN = ("answer", "final_message", "detail", "denied_tools")  # a result's fields an agent can put a secret in


class Progress:
    """
    What the events said so far: turns, the session id, the usage and the phase, for the heartbeats and a cut-short step.

    The phase (`SessionPhase`) is `starting_agent` until the harness's first event, `requesting` once it started its
    session or sent the prompt, `answering` from the agent's first text or tool call; a change is sent at once
    (`beat_now`), for a person waiting on an interactive turn.
    """

    def __init__(self, stage_id: str, timing: TurnTiming | None = None) -> None:
        self.stage_id = stage_id
        self.timing = timing or TurnTiming(None)
        self.timings: TurnTimings | None = None  # an interactive turn's, once its harness is done
        self.turns = 0
        self.session_id: str | None = None
        self.usage: Usage | None = None  # the last the harness reported: a cut-short session's
        self.phase = SessionPhase.STARTING_AGENT
        self.commands: list[AgentCommand] | None = None  # the last list the harness reported, if any

    def on_event(self, event: HarnessEvent) -> None:
        self.timing.on_event(event)
        if isinstance(event, SessionEvent):
            self.session_id = event.session_id
        elif isinstance(event, UsageEvent):
            self.usage = event.usage
            self.turns = event.usage.turns or self.turns
        elif isinstance(event, CommandsEvent):
            self.commands = event.commands
        phase = _phase_after(self.phase, event)
        changed, self.phase = phase != self.phase, phase
        self.report()
        if changed:
            beat_now()

    def report(self) -> None:
        report(f"{self.stage_id}: {self.turns} turns", self.session_id, self.phase.value)

    def reported_usage(self) -> Usage:
        """Return the usage the events reported, marked partial; `Usage()` when the session never reported any."""
        return Usage() if self.usage is None else self.usage.model_copy(update={"partial": True})

    def interrupted(self, why: str) -> HarnessResult:
        """Return the result of a harness killed before it wrote one: the session to resume, as the events said."""
        usage = self.reported_usage()
        return HarnessResult(end="interrupted", session_id=self.session_id, usage=usage, detail=why)


def _phase_after(phase: SessionPhase, event: HarnessEvent) -> SessionPhase:
    """Return the agent step's phase once `event` came: answering stays, the agent's text or tool call starts it."""
    answer = isinstance(event, (TextDeltaEvent, ToolCallEvent)) or (
        isinstance(event, MessageEvent) and event.role == "assistant"
    )
    if phase == SessionPhase.ANSWERING or answer:
        return SessionPhase.ANSWERING
    if isinstance(event, (SessionEvent, MessageEvent)):
        return SessionPhase.REQUESTING
    return phase


class HarnessRun:
    """One harness command of an agent step, its files in `folder` of the sandbox."""

    def __init__(  # noqa: PLR0913, PLR0917 - the step's parts
        self,
        runner: Runner,
        handle: WorkspaceHandle,
        folder: str,
        step: StepContext,
        progress: Progress,
        interval: float = FOLLOW_INTERVAL_S,
        *,
        push: bool = False,
    ) -> None:
        """`push`: send the events to the API after each poll that wrote some, not on the live upload's tick."""
        self._runner, self._handle, self._step, self._progress = runner, handle, step, progress
        self._folder, self._follower = folder, EventsFollower(runner, handle, folder)
        self._interval, self._push = interval, push
        self.transcript = step.log_path.with_name(TRANSCRIPT_NAME)
        self.events = step.log_path.with_name(EVENTS_NAME)
        self.stderr_tail = ""
        self.timed_out = False  # `run` reached its timeout: the harness was asked to stop, then killed
        self._bad_lines = 0
        self._deltas = False  # a text delta was written: the stored file is compacted
        self._unwritten = ""  # the deltas' text held back: it could begin a secret the next deltas complete

    async def run(self, argv: Sequence[str], env: Mapping[str, str], time_left: float | None = None) -> int:
        """
        Run the command to its end and return its exit code; `OSError` when it cannot start.

        After `time_left` seconds the harness is asked to stop, and killed `STOP_GRACE_S` later (`timed_out`).
        """
        code = -1
        with (
            self.transcript.open("w", encoding="utf-8", newline="\n") as transcript,
            self.events.open("w", encoding="utf-8", newline="\n") as events,
        ):
            follow = asyncio.create_task(self._follow(events))
            try:
                stream = self._runner.exec(
                    self._handle, argv, env=env, timeout=time_left, merge_stderr=False, grace=STOP_GRACE_S
                )
                async for item in stream:
                    if isinstance(item, ExecExit):
                        code, self.timed_out = item.exit_code, item.timed_out
                    elif item.stderr:
                        text = self._step.scrub(item.text)
                        self._step.log(f"harness: {text}")
                        self.stderr_tail = (self.stderr_tail + text + "\n")[-STDERR_TAIL:]
                    else:
                        transcript.write(self._step.scrub(item.text) + "\n")
                        transcript.flush()  # a canceled or crashed run still leaves its transcript
            finally:
                follow.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await follow
            with contextlib.suppress(RunnerError):
                await self._poll(events, final=True)  # what the harness wrote last
        return code

    async def result(self) -> HarnessResult | str:
        """
        Return the result the command wrote, or why there is none (`read_result`).

        What the agent wrote in it is scrubbed here, before a log line, a summary or an error quotes or cuts it.
        """
        result = await read_result(self._runner, self._handle, self._folder)
        if isinstance(result, str):
            return result
        data = result.model_dump(mode="json")
        written = {name: self._step.scrub_data(data[name]) for name in AGENT_WRITTEN}
        return HarnessResult.model_validate(data | written)

    async def _follow(self, events: IO[str]) -> None:
        while True:
            await asyncio.sleep(self._interval)
            with contextlib.suppress(RunnerError):  # the next poll tries again; the last one runs after the exit
                if await self._poll(events) and self._push:
                    await self._send()

    async def _send(self) -> None:
        """Push the events file to the API now; once it carried a text delta, the first delta has reached it."""
        if await self._step.push(EVENTS_NAME) and self._deltas:
            self._progress.timing.reached_api()

    async def _poll(self, events: IO[str], *, final: bool = False) -> bool:
        """Mirror the lines the harness added to `events`; return whether any was written."""
        written = events.tell()
        delta: TextDeltaEvent | None = None  # this poll's deltas so far, as one
        for raw in await self._follower.poll():
            line = self._step.scrub(raw)
            try:
                event = parse_event(line)
            except ValidationError as exc:
                self._bad_lines += 1
                if self._bad_lines == 1:
                    self._step.log(f"an events line is not a harness event: {exc.errors()[0]['msg']}")
                event = None
            if isinstance(event, TextDeltaEvent):
                delta = event if delta is None else delta.model_copy(update={"text": delta.text + event.text})
                continue
            # a message or a tool call ends the text the deltas write: nothing more could complete a secret in it
            self._write_delta(events, delta, whole=isinstance(event, MessageEvent | ToolCallEvent))
            delta = None
            events.write(line + "\n")
            if event is None:
                continue
            if isinstance(event, ProgressEvent):
                self._step.log(event.text)
            self._progress.on_event(event)
        self._write_delta(events, delta, whole=final)
        events.flush()
        return events.tell() != written

    def _write_delta(self, events: IO[str], delta: TextDeltaEvent | None, *, whole: bool) -> None:
        """Write the text held back and `delta`'s, scrubbed together; unless `whole`, keep back an end a secret may begin."""
        if delta is not None:
            self._progress.on_event(delta)
            self._unwritten += delta.text
        if not self._unwritten:
            return
        held = self._step.held_now()
        if whole:
            text, self._unwritten = scrub_held(self._unwritten, held), ""
        else:
            text, self._unwritten = scrub_held_head(self._unwritten, held)
        if text:
            written = TextDeltaEvent(text=text) if delta is None else delta.model_copy(update={"text": text})
            events.write(event_line(written) + "\n")
            self._deltas = True

    def _compact(self) -> None:
        """Write `events.jsonl` again without its text deltas, which the complete messages repeat."""
        kept = []
        for line in self.events.read_text(encoding="utf-8").splitlines(keepends=True):
            try:
                if isinstance(parse_event(line), TextDeltaEvent):
                    continue
            except ValidationError:
                pass
            kept.append(line)
        self._step.outputs[EVENTS_NAME].replace("".join(kept).encode("utf-8"))

    async def attach(self) -> None:
        """Store both transcripts: the raw one as the step's transcript, the events beside it, without their deltas."""
        if self.transcript.exists():
            await self._step.attach_transcript(self.transcript)
        if self.events.exists():
            if self._deltas:
                await asyncio.to_thread(self._compact)
            await self._step.attach(EVENTS_NAME, self.events)
