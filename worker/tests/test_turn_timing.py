"""An interactive turn's agent step logs its time to a first answer and its overhead over the model's time."""

from datetime import UTC, datetime, timedelta

from fact.core.harness_protocol import MessageEvent, TextDeltaEvent
from fact.worker.turn_timing import TurnTiming

MESSAGE_AT = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = MESSAGE_AT

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def test_a_turn_logs_its_first_answer_and_its_overhead_over_the_model() -> None:
    clock = Clock()
    timing = TurnTiming(MESSAGE_AT, clock=lambda: clock.now)

    timing.on_event(MessageEvent(role="user", text="Split it in two"))
    timing.on_event(MessageEvent(role="assistant", text="On it", at=MESSAGE_AT + timedelta(seconds=4)))  # cold resume
    clock.advance(6)
    timing.on_event(MessageEvent(role="assistant", text="Done"))  # only the first answer counts
    clock.advance(4)
    timing.model_ms = 5000  # what the harness's result reported

    assert timing.lines() == [
        "first answer 4.0 s after the person's message",
        "turn took 10.0 s, the model 5.0 s: 5.0 s of overhead",
    ]


def test_a_step_without_a_persons_message_logs_nothing_and_a_missing_model_time_is_said() -> None:
    assert TurnTiming(None).lines() == []
    clock = Clock()
    clock.advance(2)

    assert TurnTiming(MESSAGE_AT, clock=lambda: clock.now).lines() == [
        "turn took 2.0 s; the harness reported no model time"
    ]


def test_a_turn_logs_how_long_its_first_text_delta_took_from_the_harness_to_the_api() -> None:
    clock = Clock()
    timing = TurnTiming(MESSAGE_AT, clock=lambda: clock.now)
    clock.advance(3)
    timing.on_event(TextDeltaEvent(text="On", at=clock.now))  # written by the harness
    clock.advance(0.12)
    timing.on_event(TextDeltaEvent(text=" it"))
    timing.reached_api()  # the push that carried them
    clock.advance(1)
    timing.reached_api()  # later pushes change nothing

    assert "first text delta reached the API 120 ms after the harness wrote it" in timing.lines()
