"""
Ending a run from inside a step: `RunEnded` carries the run's end to the framework's lifecycle.

A required step that does not pass raises it, so a project never checks every step's outcome to stop: the lifecycle
(`fact.sdk.lifecycle`) catches it and ends the run as it says. Project code never raises or catches it.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from temporalio import workflow
from temporalio.exceptions import FailureError

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import RunEndCause, RunOutcome, StagePlace, StepOutcome
    from fact.core.run_end import RunEnd
    from fact.core.run_output_keys import TASKS_KEY
    from fact.core.types import RunResult, StepResult

if TYPE_CHECKING:
    from fact.sdk.run import Run


class RunEnded(Exception):  # noqa: N818 - not an error: the run's end, raised to unwind the steps
    """The run ends with `result`: raised by a step, caught by the lifecycle."""

    def __init__(self, result: RunResult) -> None:
        super().__init__(result.summary)
        self.result = result


def step_ended(run: Run, stage_id: str, step: StepResult) -> RunResult:
    """Return the run's end after a step that did not pass: `needs_human` if it needs a person, else `failed`."""
    outcome = RunOutcome.NEEDS_HUMAN if step.outcome == StepOutcome.NEEDS_HUMAN else RunOutcome.FAILED
    return RunResult(
        outcome=outcome, summary=f"{stage_id} ended {step.outcome}: {step.summary}", end=folded_end(run, stage_id)
    )


def step_failed(run: Run, stage_id: str, summary: str) -> RunEnded:
    """Return the `failed` end of a run whose step of `stage_id` could not run, as `summary` says."""
    return RunEnded(RunResult(outcome=RunOutcome.FAILED, summary=summary, end=folded_end(run, stage_id)))


def needs_human(summary: str, *, end: RunEnd | None = None) -> RunEnded:
    """
    Return the end of a run that needs a person, such as a loop out of attempts a person did not send round again.

    `summary` is the prose the task's comment says; `end`, when given, says as data which stage ended it and how, for
    the held card. A project may pass one or leave it out.
    """
    return RunEnded(RunResult(outcome=RunOutcome.NEEDS_HUMAN, summary=summary, end=end))


def stage_end(run: Run, stage_id: str, cause: RunEndCause, limit: int | None = None) -> RunEnd:
    """Return the `RunEnd` of `stage_id` ending the run with `cause`: at the attempt number of its last step."""
    return RunEnd(stage=stage_id, attempt=run.attempts(stage_id), limit=limit, cause=cause)


def folded_end(run: Run, stage_id: str) -> RunEnd | None:
    """
    Return the `RunEnd` of a folded stage whose last step ended the run by not passing; None for any other stage.

    No view shows a folded step but the one that ended the run, which the UI knows from this alone.
    """
    folded = any(s.id == stage_id and s.place == StagePlace.FOLDED for s in type(run.workflow).stage_manifest)
    return stage_end(run, stage_id, RunEndCause.NOT_PASSED) if folded else None


def raised_end(run: Run) -> RunEnd | None:
    """
    Return the `folded_end` of the step whose activity raised the failure ending the run, if it is a folded one.

    That is the last step begun, unless its outcome is known already: the failure is then not that step's.
    """
    stage_id, attempt = run.human.position()
    if stage_id is None or attempt is None or run.human.settled(stage_id, attempt):
        return None
    return folded_end(run, stage_id)


def run_tasks(
    earlier: dict[str, Any] | None, created: dict[str, str], edited: Sequence[str], closed: Sequence[str]
) -> dict[str, Any]:
    """Return the run's `tasks` output: what it held `earlier`, with the tasks just created (key by ref), edited and closed."""
    data = earlier or {"created": {}, "edited": [], "closed": []}
    return {
        "created": {**data["created"], **created},
        "edited": sorted({*data["edited"], *edited}),
        "closed": sorted({*data["closed"], *closed}),
    }


def step_tasks(
    earlier: object, created: Sequence[str], edited: Sequence[str], closed: Sequence[str]
) -> dict[str, list[str]]:
    """Return a step's `tasks` output, the same with its created tasks as a list of keys."""
    data = earlier if isinstance(earlier, dict) else {}
    written = {"created": created, "edited": edited, "closed": closed}
    return {name: list(dict.fromkeys([*data.get(name, []), *keys])) for name, keys in written.items()}


def filed_tasks(result: RunResult) -> str:
    """Name the tasks the run created, edited and closed (its `tasks` output), for the comment closing its task; "" for none."""
    tasks = next((o.data for o in result.outputs if o.key == TASKS_KEY), None) or {}
    return ", ".join(
        dict.fromkeys([*tasks.get("created", {}).values(), *tasks.get("edited", []), *tasks.get("closed", [])])
    )


def failure_summary(exc: FailureError) -> str:
    return f"the run failed: {exc.cause or exc}"
