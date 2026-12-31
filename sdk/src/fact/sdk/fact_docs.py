"""
fact's docs for agents, put in the workspace of a workflow with `fact_docs` each time one is prepared.

`write_fact_docs` (a workspace activity) writes them under `fact-docs/`, beside the clones (`fact.core.fact_docs`).
Best effort: a chat that changes no `.fact/` needs none, and its prompt says what to do without them.
"""

from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import WRITE_FACT_DOCS
    from fact.core.fact_docs import WriteFactDocsInput
    from fact.core.types import WorkspaceHandle

if TYPE_CHECKING:
    from fact.sdk.run import Run


async def write_fact_docs(run: Run, handle: WorkspaceHandle) -> None:
    """Write the docs for agents in the workspace just prepared; a failure is logged and the run goes on."""
    try:
        await run.activity(WRITE_FACT_DOCS, WriteFactDocsInput(run_id=run.input.run_id, handle=handle), type(None))
    except ActivityError as exc:
        run.raise_if_stopped()
        workflow.logger.warning("writing fact's docs in the workspace failed: %s", exc.cause or exc)
