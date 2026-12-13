"""
The agent step's part of an interactive turn's timings (`fact.core.turn_timings`), from the harness's messages.

A step with a person's message (`AgentStepInput.message_at`) measures how its agent started: from the step's start to
the request reaching the model (its harness's session started or its prompt sent: the first `session` or `message`
event), from there to the first token (the first text delta, tool call or `assistant` message), each at its time as the harness
saw it, and the model's time as the harness reports it (`HarnessResult.model_time_ms`). The turn was `warm` when the
session's live process took it (`HarnessResult.live_reused`), else `cold_resume` when it resumed a session and
`cold_start` when it started one. The step returns them in its result's `outputs.timings`, which the workflow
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


class TurnTiming:
    """How one agent step's agent started and answered, from the harness's messages."""

    def __init__(self, message_at: datetime | None, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.message_at = message_at
        self._clock = clock
        self.started = clock()  # the step's start: the harness and the agent start from here
        self.requested: datetime | None = None  # the session started or the prompt was sent
        self.first_answer: datetime | None = None
        self.first_delta: datetime | None = None  # when the harness wrote its first text delta
        self.delta_reached_api: datetime | None = None  # when the push that carried it was sent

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
        start = TurnStart.WARM if result.live_reused else cold
        requested = self.requested or self.first_answer
        return TurnTimings(
            start_type=start,
            agent_start_ms=None if requested is None else _ms(self.started, requested),
            first_token_ms=(
                None if self.requested is None or self.first_answer is None else _ms(self.requested, self.first_answer)
            ),
            model_ms=None if result.model_time_ms is None else round(result.model_time_ms),
        )


def _ms(start: datetime, end: datetime) -> int:
    return max(0, round((end - start).total_seconds() * 1000))
