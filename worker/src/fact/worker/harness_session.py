"""
Run a harness command for one agent step: its raw output to the transcript, its events followed, its progress reported.

The command runs through `Runner.exec` in the run's sandbox (in the run's container on `docker`); canceling the run
kills its process tree there. Its stdout is the agent's raw output, written line by line to the step's
`transcript.jsonl`; its stderr goes to the step's log. Every line it stores is scrubbed of the secrets the command was
given (`StepContext.scrubber`). While it runs, its events file is read every
`FOLLOW_INTERVAL_S` and mirrored to the step's `events.jsonl` (both sent live with the log), and the events give the
heartbeats their progress: the turns so far and the session id, which a worker that dies hands to the next attempt
(`fact.sdk.sessions`).
"""

import asyncio
import contextlib
from collections.abc import Mapping, Sequence
from typing import IO

from fact.core.harness_protocol import (
    HarnessEvent,
    ProgressEvent,
    SessionEvent,
    UsageEvent,
    parse_event,
)
from fact.core.types import Usage, WorkspaceHandle
from fact.worker.harness_files import EventsFollower
from fact.worker.heartbeats import report
from fact.worker.reporting import EVENTS_NAME, TRANSCRIPT_NAME, StepContext
from fact.worker.runners import ExecExit, Runner, RunnerError
from fact.worker.turn_timing import TurnTiming
from pydantic import ValidationError

FOLLOW_INTERVAL_S = 2.0
STDERR_TAIL = 4096


class Progress:
    """What the events said so far: turns, the session id and the usage, for the heartbeats and a cut-short step."""

    def __init__(self, stage_id: str, timing: TurnTiming | None = None) -> None:
        self.stage_id = stage_id
        self.timing = timing or TurnTiming(None)
        self.turns = 0
        self.session_id: str | None = None
        self.usage: Usage | None = None  # the last the harness reported: a cut-short session's

    def on_event(self, event: HarnessEvent) -> None:
        self.timing.on_event(event)
        if isinstance(event, SessionEvent):
            self.session_id = event.session_id
        elif isinstance(event, UsageEvent):
            self.usage = event.usage
            self.turns = event.usage.turns or self.turns
        self.report()

    def report(self) -> None:
        report(f"{self.stage_id}: {self.turns} turns", self.session_id)

    def reported_usage(self) -> Usage:
        """Return the usage the events reported, marked partial; `Usage()` when the session never reported any."""
        return Usage() if self.usage is None else self.usage.model_copy(update={"partial": True})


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
    ) -> None:
        self._runner, self._handle, self._step, self._progress = runner, handle, step, progress
        self._follower = EventsFollower(runner, handle, folder)
        self._interval = interval
        self.transcript = step.log_path.with_name(TRANSCRIPT_NAME)
        self.events = step.log_path.with_name(EVENTS_NAME)
        self.stderr_tail = ""
        self._bad_lines = 0

    async def run(self, argv: Sequence[str], env: Mapping[str, str]) -> int:
        """Run the command to its end and return its exit code; `OSError` when it cannot start."""
        code = -1
        with (
            self.transcript.open("w", encoding="utf-8", newline="\n") as transcript,
            self.events.open("w", encoding="utf-8", newline="\n") as events,
        ):
            follow = asyncio.create_task(self._follow(events))
            try:
                stream = self._runner.exec(self._handle, argv, env=env, merge_stderr=False)
                async for item in stream:
                    if isinstance(item, ExecExit):
                        code = item.exit_code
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
                await self._poll(events)  # what the harness wrote last
        return code

    async def _follow(self, events: IO[str]) -> None:
        while True:
            await asyncio.sleep(self._interval)
            with contextlib.suppress(RunnerError):  # the next poll tries again; the last one runs after the exit
                await self._poll(events)

    async def _poll(self, events: IO[str]) -> None:
        for raw in await self._follower.poll():
            line = self._step.scrub(raw)
            events.write(line + "\n")
            try:
                event = parse_event(line)
            except ValidationError as exc:
                self._bad_lines += 1
                if self._bad_lines == 1:
                    self._step.log(f"an events line is not a harness event: {exc.errors()[0]['msg']}")
                continue
            if isinstance(event, ProgressEvent):
                self._step.log(event.text)
            self._progress.on_event(event)
        events.flush()

    async def attach(self) -> None:
        """Store both transcripts: the raw one as the step's transcript, the events beside it."""
        if self.transcript.exists():
            await self._step.attach_transcript(self.transcript)
        if self.events.exists():
            await self._step.attach(EVENTS_NAME, self.events)
