"""
The runs a chat on results is about, put in its workspace each time one is prepared (`fact.core.results_files`).

`write_results` (a workspace activity) writes an index of the subject's newest runs and their agent transcripts under
`results/`, beside the clones. Best effort: without them the agent still has the results in its opening context.
"""

from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import WRITE_RESULTS
    from fact.core.results_files import WriteResultsInput, WrittenResults
    from fact.core.types import WorkspaceHandle

if TYPE_CHECKING:
    from fact.sdk.run import Run


async def write_results(run: Run, handle: WorkspaceHandle) -> None:
    """Write the results chat's runs in the workspace just prepared; a failure is logged and the chat goes on."""
    try:
        await run.activity(WRITE_RESULTS, WriteResultsInput(run_id=run.input.run_id, handle=handle), WrittenResults)
    except ActivityError as exc:
        run.raise_if_stopped()
        workflow.logger.warning("writing the runs' transcripts in the workspace failed: %s", exc.cause or exc)
