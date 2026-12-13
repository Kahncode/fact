"""An interactive turn's text deltas reach the API as they are read, a batch about every 100 ms, scrubbed as ever."""

# ruff: noqa: F811 - fixtures imported from agent_env by name; test files
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from agent_env import (
    TOKEN,
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from fact.core.harness_protocol import MessageEvent, SessionEvent, TextDeltaEvent, event_line, parse_event
from fact.core.secrets import MARKER
from fact.worker.harness_files import EventsFollower
from fact.worker.harness_session import FOLLOW_INTERVAL_S, INTERACTIVE_FOLLOW_INTERVAL_S, HarnessRun
from fact.worker.reporting import EVENTS_NAME, LOG_NAME, TRANSCRIPT_NAME
from temporalio.testing import ActivityEnvironment

HEAD, TAIL = TOKEN[:10], TOKEN[10:]
REPLY = f"The token is {TOKEN}, kept."
BATCHES = [  # what each poll reads of the events file: the reply in two batches, the secret split across them
    [event_line(SessionEvent(session_id="s-1")), event_line(TextDeltaEvent(text=f"The token is {HEAD}"))],
    [event_line(TextDeltaEvent(text=f"{TAIL}, kept."))],
    [event_line(MessageEvent(role="assistant", text=REPLY))],
]


def _deltas(text: str) -> list[str]:
    return [e.text for line in text.splitlines() if isinstance(e := parse_event(line), TextDeltaEvent)]


class Followed:
    """
    Scripts the follower's polls; notes what the API holds of the events at each poll, and each push of them.

    The harness runs until the poll after the last batch creates `released`: however slow the machine, every batch
    is read, sent and seen at the API by the next poll before the session ends.
    """

    def __init__(self, env: Env, monkeypatch: pytest.MonkeyPatch, attempt: int = 1) -> None:
        self.env, self.batches = env, [list(b) for b in BATCHES]
        self.released = env.tmp_path / f"released-{attempt}"
        self.key = f"runs/{env.handle.run_id}/implement/{attempt}/{EVENTS_NAME}"
        self.seen: list[str] = []  # the API's events file as each poll after the first found it
        self.wakes = 0  # the runner told the API it pushed the events: their streams woke at once
        self.polls = 0

        async def said_written(request: httpx.Request) -> None:
            if request.url.path.endswith("/artifact-writes") and json.loads(request.content)["key"] == self.key:
                self.wakes += 1

        env.client.event_hooks["request"] = [*env.client.event_hooks["request"], said_written]
        monkeypatch.setattr(EventsFollower, "poll", self.poll)

    async def poll(self, _follower: EventsFollower | None = None) -> list[str]:
        self.polls += 1
        if self.polls > 1 and len(self.seen) < len(BATCHES):
            self.seen.append(await self.env.artifact(self.key))
        if len(self.seen) == len(BATCHES):
            self.released.touch()  # each batch was seen at the API: the session may end
        return self.batches.pop(0) if self.batches else []


async def _run(env: Env, follow_interval: float | None, wait_for: Path | None = None, **extra: Any) -> None:  # noqa: ANN401
    harness = FakeHarness(result(final_message=REPLY), wait_for=wait_for)  # the session lasts until the polls are done
    activities = env.activities(harness, follow_interval=follow_interval, live_interval=3600)  # one tick, at start
    await ActivityEnvironment().run(activities.agent_step, env.input(**extra))


async def test_an_interactive_turn_sends_each_batch_to_the_api_before_the_next_poll(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    followed = Followed(env, monkeypatch)

    await _run(env, None, followed.released, message_at=datetime.now(UTC), message=True)

    first, second, _ = followed.seen
    # each batch was at the API, and its streams woken, before the next poll: not left to the live upload's tick
    assert _deltas(first) == ["The token is "]  # the end that could begin the secret held back
    assert _deltas(second) == ["The token is ", f"{MARKER}, kept."]  # the secret split across batches, scrubbed whole
    assert followed.wakes >= 2  # noqa: PLR2004
    assert all(HEAD not in text and TAIL not in text for text in followed.seen)
    log = env.log_file(LOG_NAME).read_text(encoding="utf-8")
    assert "first text delta reached the API" in log  # the delta's time from the harness to the API, measured


async def test_a_background_step_keeps_the_slow_follow_and_its_events_wait_for_the_upload_tick(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[tuple[float, bool]] = []
    init = HarnessRun.__init__

    def noted(run: HarnessRun, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        init(run, *args, **kwargs)
        built.append((run._interval, run._push))  # noqa: SLF001 - how the step follows its events

    monkeypatch.setattr(HarnessRun, "__init__", noted)
    followed = Followed(env, monkeypatch)

    await _run(env, None)

    assert built == [(FOLLOW_INTERVAL_S, False)]
    assert followed.wakes == 0  # nothing pushed: the events go on the live upload's tick, then at the step's end
    stored = await env.artifact(followed.key)
    assert TOKEN not in stored
    assert INTERACTIVE_FOLLOW_INTERVAL_S < FOLLOW_INTERVAL_S


async def test_the_stored_transcripts_are_the_same_whether_the_turn_streamed_or_not(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    background = Followed(env, monkeypatch, attempt=1)
    await _run(env, 0.1, background.released)  # a background step polling as fast, without pushing
    interactive = Followed(env, monkeypatch, attempt=2)
    await _run(env, None, interactive.released, attempt=2, message_at=datetime.now(UTC), message=True)

    prefix = f"runs/{env.handle.run_id}/implement"
    for name in (EVENTS_NAME, TRANSCRIPT_NAME):
        background, interactive = [await env.artifact(f"{prefix}/{n}/{name}") for n in (1, 2)]
        assert background
        assert interactive == background
