"""
How long a person waits on an interactive turn, logged on its agent step.

`docs/spec/16-decisions.md`, Interactive sessions resume fast, sets the targets. Measured from the person's message (`AgentStepInput.message_at`, the workflow's time when the step took it), so a cold
resume counts the slot, the fresh workspace and the restored session: the first answer is the harness's first
`assistant` message or text delta event (its time as the harness saw it). A turn's overhead is its whole time, message to result,
less the model's time as the harness reports it (`HarnessResult.model_time_ms`). The first text delta's way to the
API is its time as the harness saw it to the push that carried it (`fact.worker.harness_session`), the issue's target
about 200 ms.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from fact.core.harness_protocol import HarnessEvent, MessageEvent, TextDeltaEvent


class TurnTiming:
    """The first answer's time and the model's time of one agent step, from the harness's messages."""

    def __init__(self, message_at: datetime | None, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.message_at = message_at
        self._clock = clock
        self.first_answer: datetime | None = None
        self.first_delta: datetime | None = None  # when the harness wrote its first text delta
        self.delta_reached_api: datetime | None = None  # when the push that carried it was sent
        self.model_ms: float | None = None

    def on_event(self, event: HarnessEvent) -> None:
        answer = isinstance(event, TextDeltaEvent) or (isinstance(event, MessageEvent) and event.role == "assistant")
        if answer and self.first_answer is None:
            self.first_answer = event.at or self._clock()
        if isinstance(event, TextDeltaEvent) and self.first_delta is None:
            self.first_delta = event.at or self._clock()

    def reached_api(self) -> None:
        """Record that a push sent the first text delta to the API, now; later pushes change nothing."""
        if self.first_delta is not None and self.delta_reached_api is None:
            self.delta_reached_api = self._clock()

    def lines(self) -> list[str]:
        """Return what the step logs once the harness is done; nothing for a step without a person's message."""
        if self.message_at is None:
            return []
        out: list[str] = []
        if self.first_answer is not None:
            out.append(f"first answer {_seconds(self.first_answer - self.message_at)} after the person's message")
        if self.first_delta is not None and self.delta_reached_api is not None:
            took = (self.delta_reached_api - self.first_delta).total_seconds() * 1000
            out.append(f"first text delta reached the API {took:.0f} ms after the harness wrote it")
        total = (self._clock() - self.message_at).total_seconds()
        if self.model_ms is None:
            out.append(f"turn took {total:.1f} s; the harness reported no model time")
        else:
            model = self.model_ms / 1000
            out.append(f"turn took {total:.1f} s, the model {model:.1f} s: {total - model:.1f} s of overhead")
        return out


def _seconds(delta: timedelta) -> str:
    return f"{delta.total_seconds():.1f} s"
