"""A lint that fixes: the run pushes the commit `shell_step` made of its fixes before the next check."""

from fact.core.activity_contract import CHECKPOINT, SHELL_STEP
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.step_inputs import ShellStepInput
from fact.core.types import StepResult
from standard_fakes import FakeActivities
from standard_harness import run_standard
from standard_inputs import REPO
from temporalio import activity

MESSAGE = "style: lint fixes"


class FixingLint(FakeActivities):
    """The lint commits a fix each time it runs."""

    @activity.defn(name=SHELL_STEP)
    async def shell_step(self, spec: ShellStepInput) -> StepResult:
        self._call(SHELL_STEP, spec)
        outputs = {"fixed_from": "before", "fix_commit": "after"} if spec.commit_message else {}
        return StepResult(outcome=StepOutcome.PASSED, outputs=outputs)


async def test_the_run_pushes_the_lints_fixes_before_the_next_check() -> None:
    fakes = FixingLint()
    result, _ = await run_standard(fakes, "run-lint-fixes")

    assert result.outcome == RunOutcome.SUCCEEDED
    assert [(s.check, s.commit_message) for s in fakes.of(SHELL_STEP) if s.commit_message] == [("lint", MESSAGE)]
    names = [(n, getattr(s, "stage_id", None)) for n, s in fakes.calls]
    lint, test = names.index((SHELL_STEP, "lint")), names.index((SHELL_STEP, "test"))
    (pushed,) = [s for n, s in fakes.calls[lint:test] if n == CHECKPOINT]
    assert (pushed.wip, pushed.changes.stage_id, pushed.changes.since) == ("", "lint", {REPO: "before"})
