"""
The whole logs of what failed, put in the run's workspace before a fix, so its session can read and search them.

A failed check's step keeps its log whole in the artifact store (`StepResult.log_ref`), and `wait_for_ci` each failed
GitHub Actions job's (`failures[].log_ref`), while the fix's context holds only an excerpt. Before a `Checks` step's
`fix` slot or a change set's `ci_fix` slot runs, `write_failure_logs` (a workspace activity) writes each log beside the
clones, outside every repository, and returns its path by artifact key, which the context names
(`fact.sdk.failures`). Best effort: a log not written leaves the excerpt alone in the context.
"""

from collections.abc import Iterable
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import WRITE_FAILURE_LOGS
    from fact.core.step_inputs import FailureLogsInput

if TYPE_CHECKING:
    from fact.sdk.run import Run


async def write_failure_logs(run: Run, refs: Iterable[str | None]) -> dict[str, str]:
    """Write the logs `refs` name (None: a failure that kept none) in the run's workspace; return their paths by key."""
    logs = list(dict.fromkeys(ref for ref in refs if ref is not None))
    if not logs:
        return {}
    await run.pool_holds.before_step()  # a paused pool takes the workspace now, not once the logs are in it
    handle = await run.workspace()
    spec = FailureLogsInput(run_id=run.input.run_id, handle=handle, logs=logs)
    try:
        return await run.activity(WRITE_FAILURE_LOGS, spec, dict)
    except ActivityError as exc:
        workflow.logger.warning("writing the failures' logs in the workspace failed: %s", exc.cause or exc)
        return {}
