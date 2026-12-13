"""An interactive turn's agent step measures how its agent started and answered, and its first delta's way to the API."""

from datetime import UTC, datetime, timedelta

from fact.core.harness_protocol import HarnessResult, MessageEvent, SessionEvent, TextDeltaEvent
from fact.core.turn_timings import TurnStart, TurnTimings
from fact.worker.turn_timing import TurnTiming

MESSAGE_AT = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = MESSAGE_AT

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def _answered(*, live_reused: bool | None = None, model_time_ms: float | None = 5000.4) -> HarnessResult:
    return HarnessResult(end="answered", model_time_ms=model_time_ms, live_reused=live_reused)


def test_a_turn_measures_its_agent_start_its_first_token_and_the_models_time() -> None:
    clock = Clock()
    clock.advance(1)  # the step starts a second after the message
    timing = TurnTiming(MESSAGE_AT, clock=lambda: clock.now)

    timing.on_event(SessionEvent(session_id="s1", at=MESSAGE_AT + timedelta(seconds=3)))  # the request
    timing.on_event(MessageEvent(role="user", text="Split it in two"))
    timing.on_event(MessageEvent(role="assistant", text="On it", at=MESSAGE_AT + timedelta(seconds=4.5)))
    timing.on_event(MessageEvent(role="assistant", text="Done", at=MESSAGE_AT + timedelta(seconds=9)))

    assert timing.timings(_answered(), resumed=True) == TurnTimings(
        start_type=TurnStart.COLD_RESUME, agent_start_ms=2000, first_token_ms=1500, model_ms=5000
    )


def test_the_start_type_says_whether_the_live_process_took_the_turn_or_a_session_started() -> None:
    timing = TurnTiming(MESSAGE_AT)

    assert timing.timings(_answered(live_reused=True), resumed=True).start_type == TurnStart.WARM
    assert timing.timings(_answered(live_reused=False), resumed=True).start_type == TurnStart.COLD_RESUME
    assert timing.timings(_answered(live_reused=False), resumed=False).start_type == TurnStart.COLD_START


def test_a_step_without_a_persons_message_has_no_timings_and_logs_nothing() -> None:
    timing = TurnTiming(None)

    assert timing.timings(_answered(), resumed=False) is None
    assert timing.lines() == []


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

    assert timing.lines() == ["first text delta reached the API 120 ms after the harness wrote it"]
    measured = timing.timings(_answered(model_time_ms=None), resumed=False)
    assert measured == TurnTimings(start_type=TurnStart.COLD_START, agent_start_ms=3000)  # no request event seen
