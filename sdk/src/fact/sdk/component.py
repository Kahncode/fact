"""The base of the run's components (`fact.sdk.run.Run`): each holds the run it belongs to."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fact.sdk.run import Run


class Component:
    """A part of the framework the run owns (gates, agent sessions, PRs, ...); it reaches the others through `run`."""

    def __init__(self, run: Run) -> None:
        self.run = run
