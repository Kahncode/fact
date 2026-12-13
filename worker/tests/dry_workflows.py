"""A workflow whose external `Script` steps say how they run dry: one skipped with its output, one run as `dry: true`."""

from fact.core.enums import RunOutcome
from fact.core.types import RunResult
from fact.sdk import Script, Workflow, workflow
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
