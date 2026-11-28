"""Small workflows on `Workflow`, to test the lifecycle the framework runs around `steps()`."""

from fact.sdk import Agent, Workflow, workflow


@workflow("opens_then_fails")
class OpensThenFails(Workflow):
    """Opens a change set, then runs an agent step whose activity fails: a Temporal failure escapes `steps()`."""

    implement = Agent("Implement")

    async def steps(self) -> None:
        await self.open_change_set("feat: widget", "Adds the widget.")
        await self.implement()


@workflow("idle")
class Idle(Workflow):
    """Finds nothing to do."""

    async def steps(self) -> None:
        return None


@workflow("two_gates")
class TwoGates(Workflow):
    """Opens two gates at the same stage, one after the other."""

    async def steps(self) -> None:
        await self.gate("approve", {"summary": "first"})
        await self.gate("approve", {"summary": "second"})
