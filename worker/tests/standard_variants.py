"""`Standard` with its `ChangeSet` declared otherwise: how it merges and classifies are the step's own arguments."""

import copy
from typing import TYPE_CHECKING, Any

from fact.core.change_set_inputs import MergeResult
from fact.core.types import PRRef
from fact.sdk import Agent, ChangeSet, ClassifyRules, PRDescription, codex, workflow
from standard_env import load_standard

if TYPE_CHECKING:
    from fact.sdk.run import Run

Standard = load_standard().Standard


def _ship(**settings: Any) -> ChangeSet:  # noqa: ANN401 - the step's merge and classify arguments
    """`Standard`'s own `ship`, with `settings` in place of its merge and classify arguments."""
    ship = copy.copy(Standard.ship)  # its other arguments and slots as `standard.py` declares them
    if isinstance(ship.ci_fix, Agent):  # its inline fix agent, unnamed again so this class's manifest has it too
        ship.ci_fix = copy.copy(ship.ci_fix)
        ship.ci_fix._id = None  # noqa: SLF001 - named by the class it is declared in
    for name, value in settings.items():
        if not hasattr(ship, name):
            msg = f"ChangeSet has no {name!r}"
            raise TypeError(msg)
        setattr(ship, name, value)
    return ship


@workflow("standard_rebased")
class Rebased(Standard):
    ship = _ship(merge_method="rebase")


async def _merge_once_then_refuse(ship: ChangeSet, run: Run, prs: list[PRRef]) -> MergeResult:
    """Merge with fact's merge the first time, then answer a bare `refused`, as a project's own `merge` slot may."""
    if run.attempts("merge"):
        return "refused"
    return await run.pull_requests.merge_change_set(prs, ship.merge_method)


@workflow("standard_own_merge")
class OwnMerge(Standard):
    ship = _ship(merge_slot=_merge_once_then_refuse)


@workflow("standard_reviewed")
class Reviewed(Standard):
    """Waits for a person's review whatever classify says, and merges an approved PR with `rebase`."""

    ship = _ship(auto_merge=False, merge_method="rebase")


@workflow("standard_only_reviewed")
class OnlyReviewed(Standard):
    """
    `Reviewed` without the checks, review and learn steps before its PR.

    For a test that replays the run at each workflow task, whose cost grows with the square of the steps.
    """

    ship = _ship(auto_merge=False, merge_method="rebase")

    async def steps(self) -> None:
        await self.implement()
        await self.ship()


@workflow("standard_only_implements")
class OnlyImplements(Standard):
    """
    One agent session: no checks, review or PR after it, so it ends `nothing_to_do`.

    For a test that replays the run at each workflow task, as `OnlyReviewed`.
    """

    ship = _ship()

    async def steps(self) -> None:
        await self.implement()


@workflow("standard_only_waits")
class OnlyWaits(Standard):
    """A long wait alone, between two workspaces; for a test that replays the run at each workflow task."""

    ship = _ship()

    async def steps(self) -> None:
        await self.fact_run.workspace()
        await self.fact_run.long_waits.enter()
        await self.fact_run.workspace()


@workflow("standard_reviews_ambiguous")
class ReviewsAmbiguous(Standard):
    ship = _ship(classify=ClassifyRules(review_spec_ambiguous=True))


@workflow("standard_codex_once")
class CodexOnce(Standard):
    """Implements on Codex (a call's `harness`), then once more without naming one."""

    ship = _ship()

    async def steps(self) -> None:
        await self.implement(harness=codex())
        await self.implement()


@workflow("standard_left_open")
class LeftOpen(Standard):
    """Opens its PR and ends without waiting for it."""

    ship = _ship()

    async def steps(self) -> None:
        await self.implement()
        await self.fact_run.pull_requests.push(PRDescription(title="feat: widget", body="body"))
