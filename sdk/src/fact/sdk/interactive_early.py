"""
The messages a person sends before the agent's first reply: they join the first turn (`docs/spec/planning-sessions.md`, Starting).

While the session gets ready they wait here, and the first turn's prompt holds them all. One sent once that turn's agent
step runs stops the step, and the turn starts over in a new session with every message so far: the person gets one
reply, to all they wrote. A stopped step keeps its row, its tokens and its cost.

`EarlyMessages` is workflow state, filled by the `send_message` update (`fact.sdk.interactive_actions`): a restarted
worker rebuilds it from the run's history. It is read in one place, right before the agent step is scheduled and while
that step runs (`fact.sdk.agents`), so the workspace's preparation and a wait for a usage limit are never cut short.
"""

import asyncio
import contextlib
from collections.abc import Coroutine
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.types import StepResult

if TYPE_CHECKING:
    from fact.sdk.run import Run

STARTED_OVER = (
    "You already began on the request below and were stopped before you replied, because the person added to it. Files "
    "you changed then may still be changed in the workspace: look at them first (`git status`, `git diff`), and keep "
    "only what the whole request needs."
)


class StartOver(Exception):  # noqa: N818 - no error: the first turn runs again
    """The person wrote before the first reply: the turn starts over with every message."""


@dataclass
class EarlyMessages:
    """What the person sent since the session started, until the agent's first reply."""

    heading: str = ""  # goes before the messages, when the opening prompt does not end with one of the person's
    texts: list[str] = field(default_factory=list)
    recorded: list[asyncio.Task[None]] = field(default_factory=list)  # their records in the conversation
    ran: bool = False  # an agent step of the turn was stopped: it may have changed files
    _read: int = 0  # how many of `texts` the turn's prompt holds

    @property
    def unread(self) -> bool:
        return len(self.texts) > self._read

    def prompt(self, opening: str, heading: str | None = None) -> str:
        """Return the first turn's prompt: `opening`, then every message so far, which are read from here on."""
        self._read = len(self.texts)
        heading = self.heading if heading is None else heading
        return "\n\n".join([opening, *([heading] if heading and self.texts else []), *self.texts])

    def check(self) -> None:
        """Start the turn over when a message came since its prompt was written."""
        if self.unread:
            raise StartOver

    async def watch(self, run: Run, step: Coroutine[Any, Any, StepResult]) -> StepResult:
        """
        Return the agent step's result; a message sent meanwhile stops it, waits for its end and starts the turn over.

        The step's end is waited for (its cancellation type), so its agent no longer runs when the next one starts. A
        result that came with the message is left: the person wrote before they had a reply. A stop of the run wins.
        """
        running = asyncio.ensure_future(step)
        watching = asyncio.ensure_future(self._stop_on_message(running))
        try:
            result = await running
        except ActivityError, asyncio.CancelledError:
            if not self.unread or run.stop_requested():
                raise
        else:
            if not self.unread:
                return result
        finally:
            watching.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watching
        self.ran = True
        raise StartOver

    async def _stop_on_message(self, running: asyncio.Future[StepResult]) -> None:
        await workflow.wait_condition(lambda: self.unread)
        running.cancel()
