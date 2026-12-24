"""`Standard` passes its harness, its workflow file's stages and step limits to every step it runs."""

from fact.core.activity_contract import AGENT_STEP, SHELL_STEP
from fact.core.step_defaults import AgentStepDefaults, ShellStepDefaults, StepDefaultsConfig
from fact.core.types import StageSettings
from fact.sdk.step_defaults import SDK_STEP_DEFAULTS
from standard_env import load_standard
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import run_input

MAX_TURNS = 7
SHELL_MINUTES = 5


async def test_steps_get_the_workflows_harness_and_the_projects_limits() -> None:
    stages = {"review": StageSettings(prompt="review")}
    limits = StepDefaultsConfig(
        agent=AgentStepDefaults(max_turns=MAX_TURNS), shell=ShellStepDefaults(timeout_minutes=SHELL_MINUTES)
    )
    fakes = FakeActivities()
    run = run_input().model_copy(update={"stages": stages, "step_defaults": limits})
    await run_standard(fakes, "run-limits", run)
    agents = fakes.of(AGENT_STEP)
    assert agents
    sdk = SDK_STEP_DEFAULTS.agent
    harness = load_standard().CLAUDE_CODE
    assert all(a.harness == harness for a in agents)  # its class's chooser's, through each activity's payload
    assert {(a.max_turns, a.permission_mode) for a in agents} == {(MAX_TURNS, sdk.permission_mode)}
    assert {s.timeout_s for s in fakes.of(SHELL_STEP)} == {SHELL_MINUTES * 60}
