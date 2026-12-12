"""What a `Standard` test run did, read from the fake activities' calls."""

from typing import Protocol

from fact.core.activity_contract import AGENT_STEP, RECORD_OUTPUT, RECORD_RUN_FINISHED, SHELL_STEP
from fact.core.activity_inputs import ShellStepInput
from fact.core.enums import RunOutcome
from fact.core.run_end import RunEnd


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
    return [s for s in fakes.of(SHELL_STEP) if s.stage_id == "checks"]


def change_set_states(fakes: Calls) -> list[str | None]:
    """Return the states the run recorded its change set output in, in order."""
    return [r.output.state for r in fakes.of(RECORD_OUTPUT) if r.output.key == "change_set"]
