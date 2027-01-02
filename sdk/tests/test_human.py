"""`HumanSteps` state outside a workflow: steering and the status query, through the workflow's handlers."""

import logging
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fact.core.activity_contract import RECORD_MESSAGE
from fact.core.conversation import RecordMessageInput
from fact.core.gates import SteeringDelivery, SteeringInstruction, SteeringState
from fact.sdk.base import FactWorkflow
from fact.sdk.steering import STEER_MAX_CHARS, STEERING_HEADING, steering_context
from temporalio import workflow

NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)


@pytest.fixture
def flow(monkeypatch: pytest.MonkeyPatch) -> FactWorkflow:
    """Return a workflow outside Temporal: its clock fixed, its recorded messages kept in `flow.recorded`."""
    monkeypatch.setattr(workflow, "now", lambda: NOW)
    flow = FactWorkflow()
    recorded: list[RecordMessageInput] = []

    async def record(name: str, arg: RecordMessageInput) -> None:
        assert name == RECORD_MESSAGE
        recorded.append(arg)

    monkeypatch.setattr(flow.fact_run, "record", record)
    monkeypatch.setattr(flow.fact_run, "_input", SimpleNamespace(run_id="r1"))  # only its id is read
    flow.recorded = recorded
    return flow


def _instruction(text: str) -> SteeringInstruction:
    return SteeringInstruction(text=text, author="ada")  # no time: the workflow's clock


async def _next_context(flow: FactWorkflow, context: str, stage_id: str) -> str:
    """Return the context of the next session of `stage_id`, made as an agent step makes it (`fact.sdk.agents`)."""
    return steering_context(context, await flow.fact_run.human.take_steering(stage_id))


async def test_steering_goes_into_the_next_context_once_and_shows_delivered(flow: FactWorkflow) -> None:
    flow.instruct(SteeringInstruction(text="  first  ", author="octo", at=NOW))
    flow.instruct(_instruction("   "))  # blank: ignored
    flow.instruct(_instruction("second"))
    assert [i.text for i in flow.status().steering] == ["first", "second"]
    assert [i.state for i in flow.status().steering] == [SteeringState.QUEUED] * 2

    assert await _next_context(flow, "fix the tests", "review") == (
        f"fix the tests\n\n{STEERING_HEADING}\n\nfirst\n\nsecond"
    )
    assert await _next_context(flow, "fix the tests", "learn") == "fix the tests"  # once
    status = flow.status()
    first, second = status.steering
    assert (first.id, first.author, first.state, first.delivery, first.stage_id, first.delivered_at) == (
        "i1",
        "octo",
        SteeringState.DELIVERED,
        SteeringDelivery.NEXT_SESSION,
        "review",
        NOW,
    )
    assert (second.id, second.author, second.at) == ("i2", "ada", NOW)  # the workflow's clock when it came
    recorded = flow.recorded
    assert [(m.key, m.author, m.source, m.body, m.stage_id) for m in recorded] == [
        ("steering-i1", "octo", "steering", "first", "review"),
        ("steering-i2", "ada", "steering", "second", "review"),
    ]


async def test_steering_alone_is_the_whole_context(flow: FactWorkflow) -> None:
    flow.instruct(_instruction("use the fixture"))
    assert await _next_context(flow, "", "implement") == f"{STEERING_HEADING}\n\nuse the fixture"


async def test_every_instruction_at_the_limit_reaches_the_context_whole(flow: FactWorkflow) -> None:
    texts = [f"{i}" * STEER_MAX_CHARS for i in range(5)]
    for text in texts:
        flow.instruct(_instruction(text))
    assert await _next_context(flow, "", "implement") == f"{STEERING_HEADING}\n\n" + "\n\n".join(texts)


def test_an_instruction_over_the_limit_is_dropped_never_cut(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workflow, "logger", logging.getLogger("workflow"))  # Temporal's needs a workflow
    flow = FactWorkflow()
    with caplog.at_level(logging.WARNING):
        flow.instruct(_instruction("x" * (STEER_MAX_CHARS + 1)))
    assert flow.status().steering == []
    assert f"{STEER_MAX_CHARS + 1} characters" in caplog.text


def test_status_says_why_the_run_waits() -> None:
    flow = FactWorkflow()
    flow.fact_run.human.note_waiting("waiting for a free slot of the runner pool")
    assert flow.status().waiting == "waiting for a free slot of the runner pool"
    flow.fact_run.human.note_waiting(None)
    assert flow.status().waiting is None


def test_status_tracks_the_latest_stage_and_the_open_gate() -> None:
    flow = FactWorkflow()
    empty = {
        "stage": None,
        "attempt": None,
        "gate": None,
        "waiting": None,
        "outcomes": [],
        "steering": [],
        "session": None,
    }
    assert flow.status().model_dump() == empty

    flow.fact_run.next_attempt("checks")
    flow.fact_run.next_attempt("checks")
    status = flow.status()
    assert (status.stage, status.attempt, status.gate) == ("checks", 2, None)
