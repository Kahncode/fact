"""
`write_fact_docs`: fact's docs for agents, written in a run's workspace (`fact.core.fact_docs`).

The pages ship with the fact this runner runs, so nothing is downloaded and they match the version that will check the
agent's `.fact/`. A retry writes the same files again.
"""

import asyncio

from fact.core.activity_contract import WRITE_FACT_DOCS
from fact.core.agent_docs import INDEX, PAGES_DIR, AgentPage
from fact.core.fact_docs import FACT_DOCS_DIR, WriteFactDocsInput
from fact.core.logging import bind_run, get_logger
from fact.worker.harness_files import write_bytes
from fact.worker.runners import Runner, RunnerError
from fact.worker.step_protocol import root_path
from temporalio import activity
from temporalio.exceptions import ApplicationError

log = get_logger(__name__)


class FactDocsActivities:
    """fact's docs for agents, from this process's fact into a workspace."""

    def __init__(self, runner: Runner) -> None:
        self._runner = runner

    @activity.defn(name=WRITE_FACT_DOCS)
    async def write_fact_docs(self, spec: WriteFactDocsInput) -> None:
        """Write the index and every page under `fact-docs/` of the workspace, outside the clones."""

        async def write(page: str) -> None:
            content = await asyncio.to_thread((PAGES_DIR / page).read_bytes)
            await write_bytes(
                self._runner, spec.handle, root_path(self._runner, spec.handle, FACT_DOCS_DIR, page), content
            )

        pages = [INDEX, *AgentPage]
        with bind_run(spec.run_id):
            try:
                await asyncio.gather(*(write(page) for page in pages))
            except RunnerError as exc:
                msg = f"writing fact's docs in the workspace failed: {exc}"
                raise ApplicationError(msg) from exc  # retried: the runner may be busy
            log.info("fact_docs_written", pages=len(pages))
