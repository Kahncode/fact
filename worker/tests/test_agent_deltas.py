"""agent_step and the agent's text as it is written: text deltas live, kept out of the stored events, the reply returned."""

# ruff: noqa: F811 - fixtures imported from agent_env by name; test files
import json
from typing import IO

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
from fact.worker.harness_session import HarnessRun
from fact.worker.reporting import EVENTS_NAME, OUTPUT_NAMES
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


async def test_a_secret_split_across_two_polls_deltas_is_scrubbed_everywhere(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    head, tail = TOKEN[:10], TOKEN[10:]
    reply = f"The token is {TOKEN}, kept."
    batches = [  # what each poll reads of the events file: the secret's two halves a poll apart
        [event_line(SessionEvent(session_id="s-1")), event_line(TextDeltaEvent(text=f"The token is {head}"))],
        [event_line(TextDeltaEvent(text=f"{tail}, kept.")), event_line(MessageEvent(role="assistant", text=reply))],
    ]

    async def scripted(_follower: EventsFollower) -> list[str]:
        return batches.pop(0) if batches else []

    monkeypatch.setattr(EventsFollower, "poll", scripted)
    poll = HarnessRun._poll  # noqa: SLF001 - wrapped to run the two polls in turn, not by racing the follow interval

    async def follow_then_final(run: HarnessRun, events: IO[str], *, final: bool = False) -> None:
        if final:  # the command ended: one follow poll reads the first half, then the last poll the rest
            await poll(run, events)
        await poll(run, events, final=final)

    monkeypatch.setattr(HarnessRun, "_poll", follow_then_final)
    live: list[str] = []
    compact = HarnessRun._compact  # noqa: SLF001 - wrapped to read the live upload before the file is compacted

    def uploaded_then_compact(run: HarnessRun) -> None:  # every line the live upload sent of the events
        copy = run._step.outputs[EVENTS_NAME]  # noqa: SLF001 - the step's scrubbed copy, what is uploaded
        copy.catch_up(final=True)
        live.append(copy.path.read_text(encoding="utf-8"))
        compact(run)

    monkeypatch.setattr(HarnessRun, "_compact", uploaded_then_compact)
    harness = FakeHarness(result(final_message=reply))
    activities = env.activities(harness, follow_interval=3600)  # no timed poll: only the two above

    got = await ActivityEnvironment().run(activities.agent_step, env.input())

    assert not batches  # both polls read: the secret was split across them
    (seen,) = live
    # still a line per poll, the end that began the secret held back until the rest came: scrubbed whole
    assert _deltas(seen) == ["The token is ", f"{MARKER}, kept."]
    assert head not in seen
    assert tail not in seen
    stored = [await env.artifact(f"runs/{env.handle.run_id}/implement/1/{name}") for name in OUTPUT_NAMES]
    assert all(head not in text and tail not in text for text in stored)
    assert got.final_message is not None
    assert TOKEN not in got.final_message
