"""An interactive turn's agent step returns its part of the turn's timings for the workflow; any other step none."""

# ruff: noqa: F811 - the tests take the fixtures imported from agent_env by name
from datetime import UTC, datetime

from agent_env import (
    Env,
    FakeHarness,
    env,  # noqa: F401 - fixture
    handle,  # noqa: F401 - fixture
    result,
)
from fact.core.turn_timings import TIMINGS_KEY, TurnStart, TurnTimings


async def test_a_warm_turn_returns_its_timings_for_the_workflow_and_records_none_itself(env: Env) -> None:
    fake = FakeHarness(result(model_time_ms=4200.0, live_reused=True))

    got = await env.run(fake, message_at=datetime.now(UTC), message=True, resume_session_id="s-1")

    timings = TurnTimings.model_validate(got.outputs[TIMINGS_KEY])
    assert timings.start_type == TurnStart.WARM
    assert timings.model_ms == 4200  # noqa: PLR2004
    assert timings.agent_start_ms is not None
    # fact's own part, apart from the model's: the prompt, the inputs and files, the command, and the step's finish
    assert None not in (timings.inputs_ms, timings.files_ms, timings.command_ms, timings.finish_ms)
    assert TIMINGS_KEY not in (await env.step())["outputs"]  # the workflow records them, completed, once it ended


async def test_a_non_interactive_agent_step_has_no_timings(env: Env) -> None:
    got = await env.run(FakeHarness(result(model_time_ms=4200.0)))

    assert TIMINGS_KEY not in got.outputs
    assert TIMINGS_KEY not in (await env.step())["outputs"]
