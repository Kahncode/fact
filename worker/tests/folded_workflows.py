"""A workflow whose own steps are folded: a script before the PR, and the session describing the change again."""

from fact.sdk import Agent, ChangeDescription, ChangeSet, Script, Workflow, workflow


@workflow("folded_steps")
class FoldedSteps(Workflow):
    implement = Agent("Implement")
    warm = Script("Warm the cache", run=["warm"], folded=True)
    ship = ChangeSet(
        redescribe=Agent("Describe the change", answer=ChangeDescription, writes=False, ask=False, folded=True),
        on_green="wait",
    )

    async def steps(self) -> None:
        await self.implement()
        await self.warm()
        await self.ship()
