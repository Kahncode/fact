"""Workflows run dry: one whose external `Script` steps say how (skipped with its output, run as `dry: true`), a chat."""

from fact.core.enums import RunOutcome
from fact.core.types import RunResult
from fact.sdk import Agent, Script, Workflow, workflow
from pydantic import BaseModel

DRY_URL = "https://dry.example/preview"


class Deployed(BaseModel):
    url: str


@workflow("dry_scripts")
class DryScripts(Workflow):
    deploy = Script("Deploy", run=["deploy"], output=Deployed, external=True, dry=Deployed(url=DRY_URL))
    announce = Script("Announce", run=["announce"], external=True, dry="self")
    lint = Script("Lint", run=["lint"])

    async def steps(self) -> RunResult:
        deployed = await self.deploy()
        await self.announce()
        await self.lint()
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=deployed.url)


@workflow("dry_chat")
class DryChat(Workflow):
    """A chat (a light planning workspace): only a dry run keeps it out of its pool's shared sandbox."""

    light_workspace = True
    planning = True
    write = Agent("Write", prompt="implement")  # the fakes' scripted prompt

    async def steps(self) -> None:
        await self.write("context")
