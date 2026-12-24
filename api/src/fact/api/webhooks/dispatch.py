"""
Hand a stored delivery to what it is about.

The to-read list for an issue event (its issues are on it already), the access rows for a collaborator or team event, the project's recorded heads for a
`push` (one still onboarding goes live if its `.fact/` is valid now, and an active one whose `.fact/` it touched reads its
schedules again), the waiting runs for the others, and a PR closed
the end of the change sets finished runs left open (`change_set_ends`); a default branch's checks completing, or a push to it, reads its checks again.
"""

from fact.api.webhooks.access import ACCESS_EVENTS, on_access_event
from fact.api.webhooks.branch_checks import CHECK_EVENTS, read_branch_checks
from fact.api.webhooks.change_set_ends import PULL_REQUEST_EVENT, record_change_set_ends
from fact.api.webhooks.deliveries import forget_delivery
from fact.api.webhooks.issues import on_issue_event
from fact.api.webhooks.payloads import ISSUE_EVENTS, PUSH_EVENT, WAKE_EVENTS, Payload
from fact.api.webhooks.pushes import on_push
from fact.api.webhooks.wake import wake_runs
from fact.core.logging import get_logger
from starlette.datastructures import State

log = get_logger(__name__)


async def handle(state: State, delivery: str, event: str, payload: Payload, left: str | None = None) -> None:
    """
    Act on one delivery after the response; a failure is logged, and the sync or the runs' polls recover it.

    A failed delivery's id is forgotten, so a redelivery from GitHub's settings is handled again. `left`: the project
    an issue event took an issue from as it was stored (`fact.api.webhooks.issues.list_named`).
    """
    try:
        if event in ISSUE_EVENTS:
            await on_issue_event(state, event, payload, left)
        if event in ACCESS_EVENTS:
            await on_access_event(state, event, payload)
        if event == PUSH_EVENT:
            await on_push(state, payload)
        if event in WAKE_EVENTS:
            await wake_runs(state, event, payload)
        if event == PULL_REQUEST_EVENT:
            await record_change_set_ends(state, event, payload)
        if event in CHECK_EVENTS:
            await read_branch_checks(state, event, payload)
    except Exception:
        log.exception("webhook_failed", delivery=delivery, github_event=event)
        try:
            await forget_delivery(state, delivery)
        except Exception:
            log.exception("webhook_forget_failed", delivery=delivery)
