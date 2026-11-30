"""Small workflows on `Workflow` that wait for review or CI on one PR, to test webhook wakes (`fact.sdk.wakes`)."""

from fact.sdk import Workflow, workflow
from temporalio import workflow as temporal_workflow

with temporal_workflow.unsafe.imports_passed_through():
    from fact.core.types import PRRef

PR = PRRef(repo="acme/app", number=7, url="https://github.com/acme/app/pull/7", head_sha="abc123")


@workflow("waits_for_review")
class WaitsForReview(Workflow):
    """Waits for something to happen on `PR`, once."""

    async def steps(self) -> None:
        await self.fact_run.reviews.wait_for_review([PR])


@workflow("waits_for_ci")
class WaitsForCI(Workflow):
    """Waits for CI on `PR`, once."""

    async def steps(self) -> None:
        await self.fact_run.pull_requests.wait_for_ci(PR)
