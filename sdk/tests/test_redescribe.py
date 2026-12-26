"""A `ChangeSet`'s `redescribe` agent is refused at import when it could write, ask, or answer something else."""

import pytest
from fact.sdk import Agent, ChangeDescription, ChangeSet, Review


@pytest.mark.parametrize(
    ("options", "why"),
    [
        ({"answer": ChangeDescription, "ask": False}, "only reads the change"),
        ({"answer": ChangeDescription, "writes": False}, "asks no one"),
        ({"answer": Review, "ask": False, "writes": False}, "answer=ChangeDescription"),
    ],
)
def test_an_agent_that_could_write_ask_or_answer_otherwise_is_refused(options: dict, why: str) -> None:
    with pytest.raises(TypeError, match=why):
        ChangeSet(redescribe=Agent("Describe", **options))
