"""
The start kept for a background run while ready tasks wait (`docs/spec/scheduling.md`, Background runs).

Every fourth start of a project, worked out from its latest starts in the database (`run_counts.background_turn`) by the
rule the preview uses too (`BackgroundTurn.kept_before`).
"""

from fact.api.benchmark_starts import start_background
from fact.api.candidates import due_waiting
from fact.api.pools import Member
from fact.api.project_lock import Lease
from fact.api.routers.run_start import RunStarted
from fact.api.run_counts import background_turn
from fact.core.logging import get_logger
from fact.core.scheduler import ReadyTask
from starlette.datastructures import State

log = get_logger(__name__)


async def kept_start(
    state: State, member: Member, first: ReadyTask, lease: Lease, *, asking: bool
) -> RunStarted | None:
    """Start a background run before `first`, when this start is kept for one and one waits; None leaves it to a task."""
    async with state.sessions() as session:
        turn = (await background_turn(session, member.project)).model_copy(update={"asking": asking})
        if not turn.kept_before(first):
            return None
        turn = turn.model_copy(update={"due": await due_waiting(state.settings, session, member)})
    if not turn.kept_before(first) or not await lease.renew():  # a lost lease: `_first_valid` finds it too, and says so
        return None
    try:
        return await start_background(state, [member.project])
    except Exception:  # a background run that cannot start never holds the ready tasks back
        log.exception("background_start_failed", project=member.project)
        return None
