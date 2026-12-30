"""Small workflows on `Workflow`, to test the lifecycle the framework runs around `steps()`."""

from fact.core.enums import ChangeSetState, RunOutcome
from fact.core.gate_details import GateDetails
from fact.core.run_output_keys import change_set_output
from fact.core.types import PRRef, RunResult
from fact.sdk import (
    Agent,
    ChangeSet,
    Harness,
    NotificationChat,
    RunMachine,
    RunnerConfigurationError,
    Workflow,
    claude_code,
    codex,
    workflow,
)


@workflow("opens_then_fails")
class OpensThenFails(Workflow):
    """Opens a change set whose CI fails, then a fix session whose activity fails: a Temporal failure escapes."""

    ship = ChangeSet(ci_fix=Agent("Fix CI", prompt="implement"), on_green="wait")  # the fakes' scripted prompt

    async def steps(self) -> None:
        await self.ship()


@workflow("idle")
class Idle(Workflow):
    """Finds nothing to do."""

    async def steps(self) -> None:
        return None


CHAT = NotificationChat(label="Plan it", message="Plan gh:acme/widget#9.")
PREVIEW = "https://preview.example/widget"


@workflow("tells")
class Tells(Workflow):
    """Tells a person two things."""

    async def steps(self) -> None:
        await self.notify("Slow", "It took **40 min**.", severity="warning", icon="time", chat=CHAT)
        await self.notify("Up", link=PREVIEW)


@workflow("two_gates")
class TwoGates(Workflow):
    """Opens two gates at the same stage, one after the other."""

    async def steps(self) -> None:
        await self.gate("approve", {"summary": "first"})
        await self.gate("approve", {"summary": "second"}, approve="Deploy", decline="Not now")


@workflow("asks_then_fails")
class AsksThenFails(Workflow):
    """Fails with a gate open: the session it runs meanwhile does."""

    work = Agent("Work", prompt="implement")  # the fakes' scripted prompt

    async def steps(self) -> None:
        await self.fact_run.human.open_gate("approve", GateDetails(summary="Deploy?"))
        await self.work()


@workflow("writes_only")
class WritesOnly(Workflow):
    """An agent step that commits (and checkpoints), and no change set."""

    implement = Agent("Implement")

    async def steps(self) -> None:
        await self.implement()


@workflow("leaves_follow_ups")
class LeavesFollowUps(Workflow):
    """An agent step that commits nothing and leaves follow-ups, and no change set."""

    implement = Agent("Implement", writes=False)

    async def steps(self) -> None:
        await self.implement()


@workflow("leaves_follow_ups_then_fails")
class LeavesFollowUpsThenFails(Workflow):
    """An agent step that leaves follow-ups, then one that fails (its result or its activity) and ends the run."""

    implement = Agent("Implement", writes=False)
    again = Agent("Again", prompt="implement", writes=False)  # the fakes' scripted prompt

    async def steps(self) -> None:
        await self.implement()
        await self.again()


@workflow("leaves_follow_ups_then_stops")
class LeavesFollowUpsThenStops(Workflow):
    """An agent step that leaves follow-ups, then `steps()` ends the run `stopped`."""

    implement = Agent("Implement", writes=False)

    async def steps(self) -> RunResult:
        await self.implement()
        return RunResult(outcome=RunOutcome.STOPPED, summary="stopped")


@workflow("chat_fails")
class ChatFails(Workflow):
    """A chat (a light planning workspace) whose session's activity fails: a Temporal failure escapes."""

    light_workspace = True
    planning = True
    write = Agent("Write", prompt="implement")  # the fakes' scripted prompt

    async def steps(self) -> None:
        await self.write("context")


@workflow("leaves_pr_open")
class LeavesPrOpen(Workflow):
    """Records its change set open and ends: the PR waits for a person."""

    async def steps(self) -> None:
        pr = PRRef(repo="acme/widget", number=7, url="https://github.test/acme/widget/pull/7", head_sha="abc")
        await self.fact_run.lifecycle.record_output(change_set_output([pr], ChangeSetState.OPEN))


class NoDeployKeyError(RunnerConfigurationError):
    """A project's own."""


@workflow("needs_a_deploy_key")
class NeedsADeployKey(Workflow):
    """Runs its step, then finds the machine lacks what it needs, the first time."""

    implement = Agent("Implement")
    runs = 0

    async def steps(self) -> None:
        await self.implement()
        self.runs += 1
        if self.runs == 1:
            msg = "no deploy key: copy it to ~/.ssh/deploy"
            raise NoDeployKeyError(msg)


async def codex_with_a_key(run: RunMachine) -> Harness:
    """Return Codex on a machine holding its key, else Claude Code."""
    return codex() if await run.has_secret("CODEX_API_KEY") else claude_code()


@workflow("chooses_its_harness")
class ChoosesItsHarness(Workflow):
    """An agent step whose call chooses its harness from what the machine has."""

    implement = Agent("Implement")

    async def steps(self) -> None:
        await self.implement("the first context", harness=codex_with_a_key)


@workflow("asks_too_early")
class AsksTooEarly(Workflow):
    """Asks the machine for a secret before any step needed one."""

    async def steps(self) -> None:
        await self.fact_run.has_secret("CODEX_API_KEY")
