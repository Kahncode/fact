"""Workflows with project `Script` steps: one on its own, one filling `ChangeSet`'s `describe` slot."""

from fact.core.enums import RunOutcome
from fact.core.types import RunResult
from fact.sdk import Agent, ChangeSet, ChangeSetFacts, PRDescription, Script, Workflow, workflow
from pydantic import BaseModel


class Greeting(BaseModel):
    name: str


class Reply(BaseModel):
    text: str
    length: int


@workflow("scripted")
class Scripted(Workflow):
    greet = Script("Greet", run=["python", ".fact/steps/greet.py"], input=Greeting, output=Reply, max_duration="2m")

    async def steps(self) -> RunResult:
        reply = await self.greet(Greeting(name="widget"))
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=f"{reply.text} ({reply.length})")


@workflow("described_by_a_script")
class DescribedByAScript(Workflow):
    implement = Agent("Implement")
    ship = ChangeSet(
        describe=Script(
            "Describe", run=["python", ".fact/steps/describe.py"], input=ChangeSetFacts, output=PRDescription
        ),
        on_green="wait",
    )

    async def steps(self) -> None:
        await self.implement()
        await self.ship()
