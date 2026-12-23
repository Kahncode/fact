"""A step's call names its harness with a `Harness` value: anything else is a `TypeError` naming the step."""

import pytest
from fact.sdk import Agent, Workflow, codex, workflow
from fact.sdk.steps import call_harness


@workflow("test_call_harness")
class Implements(Workflow):
    implement = Agent("Implement")


def test_a_call_naming_no_harness_value_raises_naming_the_step() -> None:
    assert call_harness(Implements.implement, None) is None
    assert call_harness(Implements.implement, codex()) == codex()
    with pytest.raises(TypeError, match=r"^implement: `harness` must be a harness value"):
        call_harness(Implements.implement, "codex")
