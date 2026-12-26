"""A step's call names its harness with a `Harness` value: anything else is a `TypeError` naming the step."""

from typing import Any

import pytest
from fact.core.enums import StepOutcome
from fact.core.types import StepResult
from fact.sdk import Agent, Script, Workflow, codex, workflow
from fact.sdk.agent_results import AgentResult
from fact.sdk.step_harnesses import call_harness


@workflow("test_call_harness")
class Implements(Workflow):
    implement = Agent("Implement")


def test_a_call_naming_no_harness_value_raises_naming_the_step() -> None:
    assert call_harness(Implements.implement, None) is None
    assert call_harness(Implements.implement, codex()) == codex()
    for named in ("codex", codex):  # `codex` uncalled is no chooser
        with pytest.raises(TypeError, match=r"^implement: `harness` must be a harness value"):
            call_harness(Implements.implement, named)


class Publish(Script[Any, Any]):
    """A `Script` whose call records it ran: its `run_on` takes no harness, as every script's."""

    ran = False

    async def run_on(self, *_: Any) -> None:  # noqa: ANN401 - `Script.run_on`'s run and value
        self.ran = True


def _passes(harnesses: list[object]) -> Any:  # noqa: ANN401 - an `Agent.session` stand-in
    async def session(*_: Any, **options: Any) -> AgentResult[Any]:  # noqa: ANN401 - its run, context and options
        harnesses.append(options["harness"])
        return AgentResult(step=StepResult(outcome=StepOutcome.PASSED, summary="done"))

    return session


async def test_a_calls_harness_reaches_an_agent_then_and_a_script_then_runs_without_it(monkeypatch: Any) -> None:  # noqa: ANN401
    script = Publish("Publish", run=["publish"])
    review = Agent("Review")
    written, drafted = Agent("Write", then=script), Agent("Draft", then=review)
    harnesses: list[object] = []
    for step in (review, written, drafted):
        monkeypatch.setattr(step, "session", _passes(harnesses))

    await written.run_on(object(), harness=codex())
    await drafted.run_on(object(), harness=codex())

    assert script.ran
    assert harnesses == [codex(), codex(), codex()]  # Write's, Draft's, then Review's
