"""An interactive turn's reply: the agent's final text, never its structured answer."""

import pytest
from fact.sdk.interactive_turns import NO_REPLY, turn_reply


def test_the_reply_is_the_final_text() -> None:
    assert turn_reply("**Round 1**: which store? {see below}", {"plan_complete": False}) == (
        "**Round 1**: which store? {see below}"
    )


@pytest.mark.parametrize("final", ['{"status":"done","plan_complete":false}', "", "  "])
def test_a_final_message_that_is_the_answer_or_empty_is_no_reply(final: str) -> None:
    assert turn_reply(final, {"status": "done", "plan_complete": False}) == NO_REPLY
    assert turn_reply(final, {"question": "Which store?"}) == "Which store?"
