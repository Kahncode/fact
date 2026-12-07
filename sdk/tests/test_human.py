"""`HumanSteps` state outside a workflow: steering and the status query, through the workflow's handlers."""

import logging

import pytest
from fact.sdk.base import FactWorkflow
from fact.sdk.human import STEER_MAX_CHARS, STEERING_HEADING
from temporalio import workflow


def test_steering_is_appended_once_then_cleared() -> None:
    flow = FactWorkflow()
    flow.steer("  first  ")
    flow.steer("   ")  # blank: ignored
    flow.steer("second")
    assert flow.status().instructions == ["first", "second"]  # shown on the run page until a session takes them

    assert (
        flow.fact_run.human.with_steering("fix the tests") == f"fix the tests\n\n{STEERING_HEADING}\n\nfirst\n\nsecond"
    )
    assert flow.fact_run.human.with_steering("fix the tests") == "fix the tests"
    assert flow.status().instructions == []


def test_steering_alone_is_the_whole_context() -> None:
    flow = FactWorkflow()
    flow.steer("use the fixture")
    assert flow.fact_run.human.with_steering("") == f"{STEERING_HEADING}\n\nuse the fixture"


def test_every_instruction_at_the_limit_reaches_the_context_whole() -> None:
    flow = FactWorkflow()
    texts = [f"{i}" * STEER_MAX_CHARS for i in range(5)]
    for text in texts:
        flow.steer(text)
    assert flow.fact_run.human.with_steering("") == f"{STEERING_HEADING}\n\n" + "\n\n".join(texts)


def test_an_instruction_over_the_limit_is_dropped_never_cut(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workflow, "logger", logging.getLogger("workflow"))  # Temporal's needs a workflow
    flow = FactWorkflow()
    with caplog.at_level(logging.WARNING):
        flow.steer("x" * (STEER_MAX_CHARS + 1))
    assert flow.status().instructions == []
    assert f"{STEER_MAX_CHARS + 1} characters" in caplog.text


def test_status_says_why_the_run_waits() -> None:
    flow = FactWorkflow()
    flow.fact_run.human.note_waiting("waiting for a free slot of its runner pool")
    assert flow.status().waiting == "waiting for a free slot of its runner pool"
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
        "instructions": [],
        "session": None,
    }
    assert flow.status().model_dump() == empty

    flow.fact_run.next_attempt("checks")
    flow.fact_run.next_attempt("checks")
    status = flow.status()
    assert (status.stage, status.attempt, status.gate) == ("checks", 2, None)
