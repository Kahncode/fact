"""
fact's docs for agents in a run's workspace, for an agent that changes the project's `.fact/`.

A workflow with `fact_docs` (`fact.sdk.base.FactWorkflow`), the stock `chat`, gets every page (`fact.core.agent_docs`: the
SDK reference, the config's schemas, the authoring rules, the examples) under `FACT_DOCS_DIR`, beside the clones, so
no session pays for their length in its prompt: its agent reads the ones it needs, when it needs them. They are those
of the fact version its runner runs.
"""

from fact.core.types import WorkspaceHandle
from pydantic import BaseModel, ConfigDict

FACT_DOCS_DIR = "fact-docs"  # in the workspace, outside every repository


class WriteFactDocsInput(BaseModel):
    """`write_fact_docs`: write the docs for agents in the workspace of run `run_id`."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    handle: WorkspaceHandle
