"""Small workflows on `FactWorkflow`, to test the lifecycle the framework runs around `steps()`."""

from fact.sdk import FactWorkflow, workflow


@workflow("opens_then_fails")
class OpensThenFails(FactWorkflow):
    """Opens a change set, then runs an agent step whose activity fails: a Temporal failure escapes `steps()`."""

    async def steps(self) -> None:
        await self.prepare()
        await self.open_change_set("feat: widget", "Adds the widget.")
        await self.agent("implement", "implement")


@workflow("idle")
class Idle(FactWorkflow):
    """Finds nothing to do."""

    async def steps(self) -> None:
        return None


@workflow("two_gates")
class TwoGates(FactWorkflow):
    """Opens two gates at the same stage, one after the other."""

    async def steps(self) -> None:
        await self.gate("approve", {"summary": "first"})
        await self.gate("approve", {"summary": "second"})
