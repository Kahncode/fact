"""
The agent step's part of an interactive turn's timings (`fact.core.turn_timings`), from the harness's messages.

A step with a person's message (`AgentStepInput.message_at`) measures how its agent started: how long it waited for a
worker (Temporal's scheduled and started times), then from its start to the request reaching the model (its harness's
session started or its prompt sent: the first `session` or `message` event), in three parts: the prompt rendered
(`inputs_ms`), the step's inputs recorded and the request's files written, side by side (`files_ms`), and the harness
command started up to the request (`command_ms`); from there to the first token (the first text delta, tool call or `assistant` message), each at its time as the harness
saw it, and the model's time as the harness reports it (`HarnessResult.model_time_ms`), and, after it, from the command's end to
the step's (`finish_ms`: its result read, its transcripts stored, its outcome recorded). The turn was `warm` when the
session's live process took it (`HarnessResult.live_reused`), `prepared` when that process was started ahead by a
prepared session (`HarnessResult.live_prepared`), else `cold_resume` when it resumed a session and `cold_start` when it
started one. The step returns them in its result's `outputs.timings`, which the workflow
completes with its own phases and records on the step (`fact.sdk.turn_clock`).

The step also logs how long the first text delta took from the harness to the API (`fact.worker.harness_session`),
the issue's target about 200 ms: no phase of the turn, so not in its timings.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from fact.core.harness_protocol import (
    HarnessEvent,
    HarnessResult,
    MessageEvent,
    SessionEvent,
    TextDeltaEvent,
    ToolCallEvent,
)
from fact.core.turn_timings import TurnStart, TurnTimings
from temporalio import activity


class TurnTiming:
    """How one agent step's agent started and answered, from the harness's messages."""

    def __init__(self, message_at: datetime | None, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.message_at = message_at
        self._clock = clock
        self.started = clock()  # the step's start: the harness and the agent start from here
        self.waited_ms: int | None = None  # the step's wait for a worker, from Temporal's times
        self.rendered: datetime | None = None  # the prompt rendered
        self.written: datetime | None = None  # the inputs recorded and the request's files written
        self.command_at: datetime | None = None  # the harness command started
        self.ended: datetime | None = None  # the harness command ended
        self.requested: datetime | None = None  # the session started or the prompt was sent
        self.first_answer: datetime | None = None
        self.first_delta: datetime | None = None  # when the harness wrote its first text delta
        self.delta_reached_api: datetime | None = None  # when the push that carried it was sent

    def scheduled(self, scheduled_at: datetime | None, started_at: datetime | None) -> None:
        """Note when Temporal scheduled the step and when a worker started it."""
        if scheduled_at is not None and started_at is not None:
            self.waited_ms = _ms(scheduled_at, started_at)

    def mark_rendered(self) -> None:
        self.rendered = self._clock()

    def mark_written(self) -> None:
        self.written = self._clock()

    def mark_command(self) -> None:
        self.command_at = self._clock()

    def mark_ended(self) -> None:
        self.ended = self._clock()

    def finished(self, timings: TurnTimings) -> TurnTimings:
        """Return `timings` with the step's finish: from the command's end to now, the step's end."""
        if self.ended is None:
            return timings
        return timings.model_copy(update={"finish_ms": _ms(self.ended, self._clock())})

    def on_event(self, event: HarnessEvent) -> None:
        at = event.at or self._clock()
        answer = isinstance(event, (TextDeltaEvent, ToolCallEvent)) or (
            isinstance(event, MessageEvent) and event.role == "assistant"
        )
        if answer and self.first_answer is None:
            self.first_answer = at
        elif isinstance(event, (SessionEvent, MessageEvent)) and self.requested is None and self.first_answer is None:
            self.requested = at
        if isinstance(event, TextDeltaEvent) and self.first_delta is None:
            self.first_delta = at

    def reached_api(self) -> None:
        """Record that a push sent the first text delta to the API, now; later pushes change nothing."""
        if self.first_delta is not None and self.delta_reached_api is None:
            self.delta_reached_api = self._clock()

    def lines(self) -> list[str]:
        """Return what the step logs once the harness is done: the first text delta's way to the API, when pushed."""
        if self.message_at is None or self.first_delta is None or self.delta_reached_api is None:
            return []
        took = _ms(self.first_delta, self.delta_reached_api)
        return [f"first text delta reached the API {took} ms after the harness wrote it"]

    def timings(self, result: HarnessResult, *, resumed: bool) -> TurnTimings | None:
        """Return the agent step's part of the turn's timings; None for a step without a person's message."""
        if self.message_at is None:
            return None
        cold = TurnStart.COLD_RESUME if resumed else TurnStart.COLD_START
        start = TurnStart.PREPARED if result.live_prepared else TurnStart.WARM if result.live_reused else cold
        requested = self.requested or self.first_answer
        return TurnTimings(
            start_type=start,
            step_start_ms=self.waited_ms,
            agent_start_ms=None if requested is None else _ms(self.started, requested),
            inputs_ms=_between(self.started, self.rendered),
            files_ms=_between(self.rendered, self.written),
            command_ms=_between(self.command_at, requested),
            first_token_ms=(
                None if self.requested is None or self.first_answer is None else _ms(self.requested, self.first_answer)
            ),
            model_ms=None if result.model_time_ms is None else round(result.model_time_ms),
        )


def step_timing(message_at: datetime | None) -> TurnTiming:
    """Return the timing of the agent step running now, with its wait for a worker in Temporal's times."""
    timing = TurnTiming(message_at)
    if activity.in_activity():
        info = activity.info()
        timing.scheduled(info.current_attempt_scheduled_time, info.started_time)
    return timing


def _ms(start: datetime, end: datetime) -> int:
    return max(0, round((end - start).total_seconds() * 1000))


def _between(start: datetime | None, end: datetime | None) -> int | None:
    return None if start is None or end is None else _ms(start, end)
