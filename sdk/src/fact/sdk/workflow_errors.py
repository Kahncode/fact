"""
Workflow code errors: an exception a workflow's code raised, such as an SDK call with an argument that is gone.

`run_steps` runs the project's `steps()` for the lifecycle and gives every end but a Temporal failure as a `RunResult`.
Temporal would retry any other exception for ever, so it is handled as a runner configuration error is
(`docs/spec/project-problems.md`, Workflow code errors): the run's pool is paused until a person resumes it. One
difference: the run ends, as it never moves to fixed code. Its end has the cause `RunEndCause.CODE_ERROR`, so it counts
toward no failure cap (`fact.core.run_history`), and the pool's problem is its one notification.

Temporal's own exceptions (nondeterminism, a cancellation, an activity's failure) are never one: they are raised again.

The error is logged once, marked `CODE_ERROR_LOG`, for the worker to report what fact's own files raised
(`fact.worker.error_reports`).
"""

import traceback
from pathlib import PurePath
from typing import TYPE_CHECKING, NamedTuple

from temporalio import workflow
from temporalio.exceptions import TemporalError

with workflow.unsafe.imports_passed_through():
    from fact.core.enums import RunEndCause, RunOutcome
    from fact.core.project_extends import BASE_FOLDERS, FACT_DIR
    from fact.core.types import RunResult
    from fact.sdk.outcomes import RunEnded, stage_end
    from fact.sdk.runner_configuration import RunnerConfigurationError

if TYPE_CHECKING:
    from fact.sdk.run import Run

CODE_ERROR_LOG = "fact_workflow_code_error"  # the log record's mark: its `exc_info` is a workflow code error
NO_STAGE = "steps"  # the `RunEnd.stage` of an error raised before any stage


class CodeError(NamedTuple):
    """A workflow code error, for a person: the file and line to fix, and what was raised."""

    file: str
    line: int
    message: str

    def __str__(self) -> str:
        """Return `.fact/workflows/<name>.py, line 12: TypeError: ...`."""
        return f"{self.file}, line {self.line}: {self.message}"


def fact_dir_path(filename: str) -> str | None:
    """Return `.fact/workflows/<name>.py` for a code file of a `.fact/` folder, wherever it is on disk; else None."""
    parts = PurePath(filename).parts
    # the last one: fact itself, or a home's clone, may be under `~/.fact/`
    for at in reversed(range(len(parts) - 1)):
        if parts[at] == FACT_DIR and parts[at + 1] in BASE_FOLDERS:
            return "/".join(parts[at:])
    return None


def code_error(exc: Exception) -> CodeError:
    """Locate `exc`: the innermost line of a `.fact/` file it passed through, else the line that raised it."""
    frames = [(frame.f_code.co_filename, line, frame) for frame, line in traceback.walk_tb(exc.__traceback__)]
    message = f"{type(exc).__name__}: {exc}"
    for filename, line, _ in reversed(frames):
        if (path := fact_dir_path(filename)) is not None:
            return CodeError(path, line, message)
    _, line, frame = frames[-1]
    return CodeError(f"{frame.f_globals.get('__name__', 'unknown').replace('.', '/')}.py", line, message)


async def run_steps(run: Run) -> RunResult | None:
    """
    Run the project's `steps()`; a step that ends the run (`RunEnded`) gives its end, and so does an error of its code.

    A runner configuration error it raises itself waits for a person's fix, then `steps()` runs again.
    """
    while True:
        try:
            return await run.workflow.fact_steps()
        except RunEnded as end:
            return end.result
        except RunnerConfigurationError as exc:
            stage, _ = run.human.position()
            if not await run.pool_holds.wait_until_configured(exc, stage):
                return RunResult(outcome=RunOutcome.FAILED, summary=str(exc))
        except TemporalError:
            raise
        except Exception as exc:  # noqa: BLE001 - whatever the workflow's code raised
            return await _ended_by(run, exc)


async def _ended_by(run: Run, exc: Exception) -> RunResult:
    error = code_error(exc)
    # the worker's handler reads the source lines to report it: no restriction of the sandbox applies to it
    with workflow.unsafe.sandbox_unrestricted(), workflow.unsafe.imports_passed_through():
        workflow.logger.warning("workflow code error: %s", error, exc_info=exc, extra={CODE_ERROR_LOG: True})
    stage, _ = run.human.position()
    await run.pool_holds.pause_for_code_error(error, stage)
    end = stage_end(run, stage or NO_STAGE, RunEndCause.CODE_ERROR)
    return RunResult(outcome=RunOutcome.FAILED, summary=f"the workflow's code raised an error: {error}", end=end)
