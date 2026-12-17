"""
`seed_home`: what the factory's `onboard` workflow does to an empty home (`docs/spec/onboarding.md`, The workflow).
"""

from typing import TYPE_CHECKING

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import SEED_HOME
    from fact.core.onboarding import SeedHomeInput
    from fact.core.types import RepoCheckout

if TYPE_CHECKING:
    from fact.sdk.base import FactWorkflow


async def seed_home(owner: FactWorkflow, home: RepoCheckout) -> None:
    """Give an empty home its first commit (a README on its default branch); a home with a commit is left as it is."""
    run = owner.fact_run
    spec = SeedHomeInput(run_id=run.input.run_id, home=home.full_name, default_branch=home.default_branch)
    await run.activity(SEED_HOME, spec, type(None))
