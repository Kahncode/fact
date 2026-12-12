"""`Standard` takes prompts and fix limits from its workflow file's stages over what its code declares."""

from fact.core.enums import RunOutcome
from fact.core.types import StageSettings
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import run_input
from standard_results import agent_sessions


async def test_the_workflow_file_sets_prompts_and_fix_limits() -> None:
    stages = {
        "implement": StageSettings(prompt="implement_v2"),
        "checks": StageSettings(prompt="fix_checks_v2", max_fixes=1),
    }
    fakes = FakeActivities(test_failures=100)  # never green: out of fixes, the gate is rejected
    result, _ = await run_standard(fakes, "run-file", run_input().model_copy(update={"stages": stages}))

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert [(stage, prompt) for stage, _, prompt in agent_sessions(fakes)] == [
        ("implement", "implement_v2"),
        ("implement", "fix_checks_v2"),  # one fix, not the code's three
    ]


async def test_the_workflow_file_sets_the_ci_fix_limit() -> None:
    fakes = FakeActivities(ci_failures=100)
    run = run_input().model_copy(update={"stages": {"wait_for_ci": StageSettings(max_fixes=0)}})
    result, _ = await run_standard(fakes, "run-file-ci", run)

    assert result.outcome == RunOutcome.NEEDS_HUMAN
    assert [s for s in agent_sessions(fakes) if s[0] == "fix_ci"] == []  # gives up at once, not after two fixes
