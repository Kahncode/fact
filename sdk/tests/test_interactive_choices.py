"""The choice an `Interactive` step's first turn runs on: the run's pick, else the resumed draft's, else the default."""

import pytest
from fact.core.saved_sessions import SavedSession
from fact.core.types import RunInput, Task
from fact.sdk import Interactive, claude_code, codex
from fact.sdk.interactive_choices import opening_choice

STEP = Interactive(
    "Plan", choices={"Opus": claude_code(model="opus"), "Sonnet": claude_code(model="sonnet"), "GPT": codex()}
)
STEP.__set_name__(object, "plan")  # as a workflow's class attribute `plan`


@pytest.mark.parametrize(
    ("picked", "drafted", "off", "opens"),
    [
        (None, None, {}, "Opus"),  # a new chat: the default
        ("GPT", None, {}, "GPT"),  # picked before the first message
        (None, "Sonnet", {}, "Sonnet"),  # a draft resumes on its own pick
        ("Opus", "Sonnet", {}, "Opus"),  # a new model on the draft's harness
        ("GPT", "Sonnet", {}, "Sonnet"),  # another harness cannot resume the draft's session
        ("GPT", None, {"GPT": "No runner pool has Codex"}, "Opus"),  # no pool can run it
    ],
)
def test_the_first_turn_runs_on_the_pick_the_draft_s_or_the_default(
    picked: str | None, drafted: str | None, off: dict[str, str], opens: str
) -> None:
    saved = SavedSession(run_id="r-0", stage_id="plan", session_id="s-0", choice=drafted) if drafted else None
    run = RunInput(
        run_id="r-1",
        project="acme",
        task=Task(key="fact:acme/plan-1", id="plan-1", title="x"),
        choice=picked,
        resumed_session=saved,
        choices_off=off,
    )

    assert opening_choice(STEP, run) == opens
