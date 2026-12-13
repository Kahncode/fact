"""
The failed CI jobs' whole logs, put in the run's workspace before a CI fix, so its session can read and search them.

`wait_for_ci` keeps each failed GitHub Actions job's log whole in the artifact store (`failures[].log_ref`) and hands
the fix only an excerpt. Before the `ci_fix` slot runs, `write_ci_logs` (a workspace activity) writes each of them
beside the clones, outside every repository, and returns its path by artifact key, which the fix's context names
(`fact.sdk.failures.ci_failure_context`). Best effort: a log not written leaves the excerpt alone in the context.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import WRITE_CI_LOGS
    from fact.core.change_set_inputs import CILogsInput
    from fact.core.types import PRRef, StepResult

if TYPE_CHECKING:
    from fact.sdk.run import Run


def log_refs(failed: Sequence[tuple[PRRef, StepResult]]) -> list[str]:
    """Return the artifact key of each failed job's whole log, in order, each once."""
    refs: list[str] = []
    for _, step in failed:
        jobs = step.outputs.get("failures")
        for job in jobs if isinstance(jobs, list) else []:
            ref = job.get("log_ref") if isinstance(job, dict) else None
            if isinstance(ref, str) and ref not in refs:
                refs.append(ref)
    return refs


async def write_ci_logs(run: Run, failed: Sequence[tuple[PRRef, StepResult]]) -> dict[str, str]:
    """Write the failed jobs' whole logs in the run's workspace; return each one's path by artifact key."""
    refs = log_refs(failed)
    if not refs:
        return {}
    handle = await run.workspace()
    try:
        return await run.activity(WRITE_CI_LOGS, CILogsInput(run_id=run.input.run_id, handle=handle, logs=refs), dict)
    except ActivityError as exc:
        workflow.logger.warning("writing the CI logs in the workspace failed: %s", exc.cause or exc)
        return {}
