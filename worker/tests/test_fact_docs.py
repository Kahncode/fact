"""`write_fact_docs` on the local runner: fact's docs for agents, as files beside the clones."""

from pathlib import Path

from fact.core.agent_docs import INDEX, PAGES_DIR, AgentPage
from fact.core.fact_docs import FACT_DOCS_DIR, WriteFactDocsInput
from fact.core.settings import Settings
from fact.core.types import WorkspaceHandle
from fact.worker.activities.fact_docs import FactDocsActivities
from fact.worker.runners.local import LocalRunner
from temporalio.testing import ActivityEnvironment


async def test_every_page_is_beside_the_clones_and_writing_again_changes_nothing(tmp_path: Path) -> None:
    root = tmp_path / "chat wörk"
    handle = WorkspaceHandle(run_id="chat", root=str(root), task_queue="q", repos={"acme/app": str(root / "app")})
    write = FactDocsActivities(LocalRunner(Settings())).write_fact_docs
    for _ in range(2):
        await ActivityEnvironment().run(write, WriteFactDocsInput(run_id="chat", handle=handle))

    docs = root / FACT_DOCS_DIR
    assert {p.name for p in docs.iterdir()} == {INDEX, *AgentPage}
    assert (docs / AgentPage.SDK).read_bytes() == (PAGES_DIR / AgentPage.SDK).read_bytes()
    assert not (root / "app").exists()  # nothing in a repository, whose checkpoint would commit it
