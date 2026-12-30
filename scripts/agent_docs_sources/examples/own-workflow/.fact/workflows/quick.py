"""Quick: implement a small task, loop lint and test, and open the PR for a person to review."""

from fact.sdk import Agent, ChangeSet, Checks, RunResult, Workflow, claude_code, workflow


@workflow("quick")
class Quick(Workflow):
    harness = claude_code()  # every agent step of this workflow, on Claude Code's default model

    implement = Agent("Implement")  # its prompt is the stage id's, .fact/prompts/implement.md (the base's)
    checks = Checks(["lint", "test"], fix=implement, max_fixes=2)
    ship = ChangeSet(ci_fix=Agent("Fix CI", prompt="fix_ci"), max_ci_fixes=1, rework=implement)

    async def steps(self) -> RunResult | None:
        await self.implement()
        await self.checks()
        await self.ship()
        if (reason := self.nothing_to_change) is not None:  # the agent found nothing to do: a person may disagree
            await self.notify(f"{self.task_name}: nothing to change", reason, severity="warning")
        return None

    async def rework(self, context: str) -> None:
        """Implement again with the review that asked for changes, then check it again."""
        await self.implement(context)
        await self.checks()
