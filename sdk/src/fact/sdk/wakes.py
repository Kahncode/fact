"""
Webhook wakes, a component of the run: a `github_event` signal makes a wait on that PR or issue poll GitHub at once.

Once fact is hosted, a webhook delivery about a PR or issue (a review, a comment, a check suite) signals the runs
waiting on it (`fact.api.webhooks`). GitHub stays the state: the signal carries no event to act on, it only wakes the
wait, which reads GitHub again now. Each wait names its targets (`fact.core.gates.wake_target`: `repo#number`):
`sleep` is a timer a wake cuts short (`wait_for_ci`), `race` runs a poll activity and, on a wake, cancels it (its
running attempt, or the retry backoff between two) and schedules it again at once (`wait_for_review`,
`wait_for_answer`). A wake while nothing waits on the target changes nothing: each wait only counts the wakes that
arrive during it. A wake never changes how often a wait polls; without webhooks nothing signals, and the waits only poll.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from datetime import timedelta
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.gates import GitHubEvent, wake_target
    from fact.sdk.component import Component

if TYPE_CHECKING:
    from fact.sdk.run import Run


class Wakes(Component):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._counts: dict[str, int] = {}  # wakes received per target, since the run started

    def note(self, event: GitHubEvent) -> None:
        """Count a `github_event` signal against its PR or issue."""
        target = wake_target(event.repo, event.number)
        self._counts[target] = self._counts.get(target, 0) + 1
        workflow.logger.info("woken by GitHub (%s) on %s", event.event or "an event", target)

    def mark(self, targets: Iterable[str]) -> int:
        """Return how many wakes `targets` got so far: a wait compares against it."""
        return sum(self._counts.get(t, 0) for t in targets)

    async def sleep(self, targets: list[str], duration: timedelta, since: int | None = None) -> bool:
        """
        Sleep `duration` on a workflow timer, cut short by a wake on one of `targets`; return whether woken.

        `since` is a `mark` taken before the poll this sleep follows, so a wake that came during the poll counts and
        the sleep returns at once; without it, only wakes from now on count.
        """
        mark = self.mark(targets) if since is None else since
        try:
            await workflow.wait_condition(lambda: self.mark(targets) != mark, timeout=duration)
        except TimeoutError:
            return False
        return True

    async def race[T](self, targets: list[str], poll: Callable[[], Awaitable[T]]) -> T:
        """
        Await `poll()` (an activity) until it returns; each wake on `targets` meanwhile cancels it and polls again.

        Its error is raised as it is; a cancellation of the caller cancels the poll too.
        """
        while True:
            mark = self.mark(targets)
            call = asyncio.ensure_future(poll())
            woken = asyncio.ensure_future(workflow.wait_condition(lambda m=mark: self.mark(targets) != m))
            try:
                await asyncio.wait([call, woken], return_when=asyncio.FIRST_COMPLETED)
            except BaseException:
                call.cancel()
                raise
            finally:
                woken.cancel()
            if call.done():
                return call.result()
            call.cancel()
            try:
                return await call  # it ended as it was canceled: its answer stands
            except asyncio.CancelledError, ActivityError:
                continue  # canceled (or failed meanwhile): poll again now
