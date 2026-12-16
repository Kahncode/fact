"""An interactive turn's reply: its answer's `reply`, else the agent's final text, never its structured answer."""

import pytest
from fact.sdk.interactive_turns import NO_REPLY, turn_reply, turn_schema
from pydantic import BaseModel


class _Tasks(BaseModel):
    tasks: list[str]


@pytest.mark.parametrize("output", [None, _Tasks])
def test_every_turns_answer_requires_its_reply_written_first(output: type[BaseModel] | None) -> None:
    schema = turn_schema(output)
    assert schema["required"] == ["reply"]
    assert next(iter(schema["properties"])) == "reply"
    assert schema["properties"]["reply"]["type"] == "string"
    assert ("output" in schema["properties"]) == (output is not None)


@pytest.mark.parametrize("final", ["Asking round 1.", "", '{"reply": "x"}'])
def test_the_reply_is_the_answers_reply_whatever_the_final_text(final: str) -> None:
    # a progress update (a `thinking` block) leaves no text, or only a summary: the answer holds the whole reply
    reply = "**Round 1**\n\n1.1 Which store? Recommended: Postgres."
    assert turn_reply(final, {"reply": reply, "question": "Which store?"}) == reply


def test_without_a_reply_the_reply_is_the_final_text() -> None:
    assert turn_reply("**Round 1**: which store? {see below}", {"reply": " ", "plan_complete": False}) == (
        "**Round 1**: which store? {see below}"
    )


@pytest.mark.parametrize("final", ['{"status":"done","plan_complete":false}', "", "  "])
def test_a_final_message_that_is_the_answer_or_empty_is_no_reply(final: str) -> None:
    assert turn_reply(final, {"status": "done", "plan_complete": False}) == NO_REPLY
    assert turn_reply(final, {"question": "Which store?"}) == "Which store?"
