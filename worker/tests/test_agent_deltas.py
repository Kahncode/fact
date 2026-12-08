"""agent_step and the agent's text as it is written: text deltas live, kept out of the stored events, the reply returned."""

# ruff: noqa: F811 - fixtures imported from agent_env by name; test files
import json

import pytest
from agent_env import (
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from fact.core.harness_protocol import MessageEvent, SessionEvent, TextDeltaEvent, event_line, parse_event
from fact.worker.harness_session import HarnessRun
from temporalio.testing import ActivityEnvironment

DELTAS = ["**Round 1**", "\n\n1.1 Which", " storage?"]
REPLY = "".join(DELTAS)
EVENTS = [
    event_line(SessionEvent(session_id="s-1")),
    *(event_line(TextDeltaEvent(text=text)) for text in DELTAS),
    event_line(MessageEvent(role="assistant", text=REPLY)),
]


def _deltas(text: str) -> list[str]:
    return [e.text for line in text.splitlines() if isinstance(e := parse_event(line), TextDeltaEvent)]


async def test_a_poll_s_deltas_go_live_as_one_line_and_the_stored_events_keep_only_the_message(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = FakeHarness(result(final_message=REPLY))
    harness.folder = env.tmp_path
    script = json.loads(harness.script().read_text(encoding="utf-8"))
    script["events"] = EVENTS
    path = env.tmp_path / "deltas.json"
    path.write_text(json.dumps(script), encoding="utf-8")
    harness.script = lambda: path  # type: ignore[method-assign]
    live: list[str] = []
    compact = HarnessRun._compact  # noqa: SLF001 - wrapped to read the live file before it is compacted

    def seen_then_compact(run: HarnessRun) -> None:  # the live file as it stands once the last poll wrote it
        live.append(run.events.read_text(encoding="utf-8"))
        compact(run)

    monkeypatch.setattr(HarnessRun, "_compact", seen_then_compact)

    activities = env.activities(harness, follow_interval=3600)  # one poll, the last: no poll splits the deltas
    got = await ActivityEnvironment().run(activities.agent_step, env.input())

    (seen,) = live
    assert _deltas(seen) == [REPLY]  # one line for the poll's three deltas
    stored = await env.artifact(f"runs/{env.handle.run_id}/implement/1/events.jsonl")
    assert stored.splitlines() == [EVENTS[0], EVENTS[-1]]  # the message repeats them: the stored file drops them
    assert got.final_message == REPLY  # the session answered: its final text, an interactive turn's reply
