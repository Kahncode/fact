"""
Workflows with an `Interactive` step whose Apply says what it would create; `LightPlanning`'s workspace is light.

`OwnHarnessPlanning`'s harness resumes but does not keep a session alive (no `live_session`).
"""

from fact.core.enums import RunOutcome
from fact.core.types import RunResult
from fact.sdk import Interactive, PRDescription, Script, Workflow, claude_code, codex, first_usable, harness, workflow
from pydantic import BaseModel


class Proposal(BaseModel):
    tasks: list[str]


@workflow("planning")
class Planning(Workflow):
    plan = Interactive("Plan", prompt="plan", output=Proposal)

    async def steps(self) -> RunResult:
        proposal = await self.plan("an idea", apply=self.create)
        return RunResult(outcome=RunOutcome.SUCCEEDED, summary=",".join(proposal.tasks) if proposal else "none")

    async def create(self, proposal: Proposal) -> str:
        return f"created {', '.join(proposal.tasks)}"


@workflow("light-planning")
class LightPlanning(Workflow):
    light_workspace = True

    plan = Interactive("Plan", prompt="plan", output=Proposal)

    async def steps(self) -> None:
        await self.plan("an idea")


@workflow("own-harness-planning")
class OwnHarnessPlanning(Planning):
    plan = Interactive(
        "Plan", prompt="plan", output=Proposal, harness=harness(command=["my-agent"], capabilities=["resume"])
    )


@workflow("prepared-planning")
class PreparedPlanning(LightPlanning):
    """A planning chat in a light workspace, as `fact.prepare_session` prepares one before its first message."""

    planning = True


@workflow("prepared-either")
class PreparedEither(PreparedPlanning):
    """`PreparedPlanning` on Claude Code or Codex, whichever its machine has."""

    harness = first_usable([claude_code(), codex()])


@workflow("draft-planning")
class DraftPlanning(PreparedPlanning):
    """A planning session: it ends with its commit, and restores a draft's own agent session."""

    async def steps(self) -> None:
        await self.plan("an idea", commit=self.commit)

    async def commit(self, proposal: Proposal) -> str:
        return f"committed {', '.join(proposal.tasks)}"


@workflow("draft-either")
class DraftEither(DraftPlanning):
    """`DraftPlanning` on Claude Code or Codex, whichever its machine has."""

    harness = first_usable([claude_code(), codex()])


@workflow("editing")
class Editing(Workflow):
    """An editing session: its turns change `.fact/**` alone, checked after each, and its commit opens its PR."""

    light_workspace = True
    planning = True

    check = Script("Check .fact/", run=["fact-check", ".fact"], writes=False)
    edit = Interactive("Edit", prompt="plan", output=PRDescription, paths=(".fact/**",), check=check)

    async def steps(self) -> None:
        await self.edit("an idea", commit=self.commit_pr)
