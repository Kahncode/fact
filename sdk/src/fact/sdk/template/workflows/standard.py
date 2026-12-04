"""
Standard: from a task to a PR, then through review to the merge (fact's stock workflow, written by onboarding).

Implement (the workspace is prepared and set up for it); loop lint and test with fix sessions; review against the
acceptance criteria, `address` if it asks for changes; `learn`; then `ship`, the `ChangeSet` step, which opens the PR,
loops CI with `fix_ci` sessions, and once CI is green classifies the change set: one routed `auto_merge` is merged by
fact, any other waits for a person's review on GitHub. A review requesting changes runs `rework`, the chain again from
implement on the same PR. Change it as the project needs: it is the project's own code from here on.
"""

from fact.sdk import Agent, ChangeSet, Checks, Review, RunResult, Workflow, claude_code, review_context, workflow

MAX_FIX_ATTEMPTS = 3
MAX_CI_FIX_ATTEMPTS = 2


@workflow("standard")
class Standard(Workflow):
    harness = claude_code()  # every agent step's: Claude Code on sonnet; a step may name its own (`harness=`)
    implement = Agent("Implement")
    checks = Checks("Lint and test", ["lint", "test"], fix=implement, max_fixes=MAX_FIX_ATTEMPTS)
    review = Agent("Review", answer=Review, pr_text=False, writes=False)  # reads only: no checkpoint
    address = Agent("Address review", prompt="address_review", then=checks, pr_text=False)
    learn = Agent("Learn", required=False)  # one that does not pass leaves the earlier PR text in place
    ship = ChangeSet(
        ci_fix=Agent("Fix CI", prompt="fix_ci"),
        max_ci_fixes=MAX_CI_FIX_ATTEMPTS,
        on_green="merge",
        rework=implement,
    )

    async def steps(self) -> RunResult | None:
        review = await self._implemented()
        await self.learn()
        await self.ship(review=review)
        return None

    async def rework(self, context: str) -> Review:
        """Run the chain again from implement, with the review that asked for changes as its steering."""
        review = await self._implemented(context)
        await self.learn()
        return review

    async def _implemented(self, context: str = "") -> Review:
        """Implement (with `context`), loop the checks, review and address it; return the review."""
        await self.implement(context)
        await self.checks()
        review = (await self.review()).answer
        if review is not None and review.needs_changes:  # one round; `address` loops the checks again
            await self.address(review_context(review))
        return review or Review()
