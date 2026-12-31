"""What a `Standard` test run did, read from the fake activities' calls, and the failed check they script."""

from typing import Protocol

from fact.core.activity_contract import AGENT_STEP, RECORD_OUTPUT, RECORD_RUN_FINISHED, SHELL_STEP
from fact.core.artifacts import step_key
from fact.core.enums import RunOutcome, StepOutcome
from fact.core.run_end import RunEnd
from fact.core.step_inputs import ShellStepInput
from fact.core.types import StepResult


class Calls(Protocol):
    def of(self, name: str) -> list: ...


def agent_sessions(fakes: Calls) -> list[tuple[str, int, str]]:
    return [(s.stage_id, s.attempt, s.prompt_name) for s in fakes.of(AGENT_STEP)]


def finished(fakes: Calls) -> RunOutcome:
    (finished,) = fakes.of(RECORD_RUN_FINISHED)
    return finished.outcome


def finished_end(fakes: Calls) -> RunEnd | None:
    """Return the `end` the run recorded with its end: which stage ended it and how."""
    (finished,) = fakes.of(RECORD_RUN_FINISHED)
    return finished.end


def checks(fakes: Calls) -> list[ShellStepInput]:
    return [s for s in fakes.of(SHELL_STEP) if s.check != "setup"]


def failed_test(spec: ShellStepInput) -> StepResult:
    """Return a failed `test` check as `shell_step` reports it, its whole log stored."""
    return StepResult(
        outcome=StepOutcome.FAILED_CHECKS,
        summary="`pytest` exited with 1",
        outputs={"command": ["pytest"], "exit_code": 1, "failure_output": "FAILED test_widget"},
        log_ref=step_key(spec.run_id, spec.stage_id, spec.attempt, "output.log"),
    )


def change_set_states(fakes: Calls) -> list[str | None]:
    """Return the states the run recorded its change set output in, in order."""
    return [r.output.state for r in fakes.of(RECORD_OUTPUT) if r.output.key == "change_set"]
