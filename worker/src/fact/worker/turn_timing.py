"""
How long a person waits on an interactive turn, logged on its agent step.

`docs/spec/16-decisions.md`, Interactive sessions resume fast, sets the targets. Measured from the person's message (`AgentStepInput.message_at`, the workflow's time when the step took it), so a cold
resume counts the slot, the fresh workspace and the restored session: the first answer is the first `assistant`
message of the harness's stream. A turn's overhead is its whole time, message to result, less the model's time as the
harness reports it (Claude Code's `duration_api_ms`, summed over the session's `result` messages).
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any


class TurnTiming:
    """The first answer's time and the model's time of one agent step, from the harness's messages."""

    def __init__(self, message_at: datetime | None, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.message_at = message_at
        self._clock = clock
        self.first_answer: datetime | None = None
        self.model_ms: float | None = None

    def on_message(self, message: dict[str, Any]) -> None:
        message_type = message.get("type")
        if message_type == "assistant" and self.first_answer is None:
            self.first_answer = self._clock()
        elif message_type == "result" and isinstance(api := message.get("duration_api_ms"), int | float):
            self.model_ms = (self.model_ms or 0.0) + float(api)

    def lines(self) -> list[str]:
        """Return what the step logs once the harness is done; nothing for a step without a person's message."""
        if self.message_at is None:
            return []
        out: list[str] = []
        if self.first_answer is not None:
            out.append(f"first answer {_seconds(self.first_answer - self.message_at)} after the person's message")
        total = (self._clock() - self.message_at).total_seconds()
        if self.model_ms is None:
            out.append(f"turn took {total:.1f} s; the harness reported no model time")
        else:
            model = self.model_ms / 1000
            out.append(f"turn took {total:.1f} s, the model {model:.1f} s: {total - model:.1f} s of overhead")
        return out


def _seconds(delta: timedelta) -> str:
    return f"{delta.total_seconds():.1f} s"
