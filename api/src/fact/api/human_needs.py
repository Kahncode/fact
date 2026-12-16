"""
What each inbox item that waits on a person needs from them: a person's action, or an instruction.

Every item waiting on a person shows what it needs (`fact.core.enums.HumanNeed`, `docs/spec/11-ui-and-notifications.md`,
Inbox), read from state, never stored on the notification:

- a `gate_waiting`: its gate's `human_need`, from the details its gate step recorded (`fact.sdk.asking`); None for a gate
  that is a choice (onboarding's `review` and `connect`, a project's own), answered with Approve or Decline, or the
  names its workflow gave them (`approve_label`, `decline_label`); checks out of fixes need a `retry`. Onboarding's
  two gates say their own card (`card`, `fact.core.enums.GateCard`) and the project they are about (`subject`);
- a `task_held`: from what held the task. With no run (a person's task, a hold set by hand, untrusted text, a routing
  failure) a person acts and answers Done; held by a run's end or the failure cap, it needs an instruction to reschedule.

Any other notification type needs neither.
"""

from collections.abc import Sequence
from typing import Any, NamedTuple

from fact.core.enums import GateCard, HumanNeed, NotificationType, StepExecutor
from fact.core.gates import APPROVE_LABEL, DECLINE_LABEL, GATE_CARD, GATE_SUBJECT
from fact.core.models import Notification, Step
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

GATE_KEY = ":gate:"  # a `gate_waiting`'s dedupe key: `<run id>:gate:<gate id>`


def gate_id_of(item: Notification) -> str | None:
    """Return the gate a `gate_waiting` asks about, from its key; None for any other notification."""
    if item.notification_type != NotificationType.GATE_WAITING:
        return None
    _, found, gate_id = item.dedupe_key.partition(GATE_KEY)
    return (gate_id or None) if found else None


class ItemNeed(NamedTuple):
    """
    What an item needs (None for a gate that is a choice), and the names its workflow gave the choice's buttons.

    `card` and `subject`: an onboarding gate's own card, and the project it is about (`GateCard`).
    """

    human_need: HumanNeed | None = None
    approve_label: str | None = None
    decline_label: str | None = None
    card: GateCard | None = None
    subject: str | None = None


def _held_need(item: Notification) -> ItemNeed:
    return ItemNeed(HumanNeed.INSTRUCTION if item.run_id else HumanNeed.ACTION)


def _label(details: dict[str, Any], field: str) -> str | None:
    label = details.get(field)
    return label if isinstance(label, str) and label else None


def _gate_need(step: Step) -> tuple[str, ItemNeed] | None:
    outputs = step.outputs or {}
    details, gate_id = outputs.get("details"), outputs.get("gate_id")
    if not isinstance(gate_id, str) or not isinstance(details, dict):
        return None
    need, card = details.get("human_need"), details.get(GATE_CARD)
    return gate_id, ItemNeed(
        HumanNeed(need) if need in {n.value for n in HumanNeed} else None,
        _label(details, APPROVE_LABEL),
        _label(details, DECLINE_LABEL),
        GateCard(card) if card in {c.value for c in GateCard} else None,
        _label(details, GATE_SUBJECT),
    )


async def _gate_needs(session: AsyncSession, gates: Sequence[Notification]) -> dict[tuple[str, str], ItemNeed]:
    """Return each gate's need by run and gate id, from its gate step's details."""
    run_ids = {item.run_id for item in gates if item.run_id}
    if not run_ids:
        return {}
    query = select(Step).where(Step.run_id.in_(run_ids), Step.executor == StepExecutor.GATE)
    needs: dict[tuple[str, str], ItemNeed] = {}
    for step in (await session.scalars(query)).all():
        if found := _gate_need(step):
            needs[step.run_id, found[0]] = found[1]
    return needs


async def human_needs(session: AsyncSession, items: Sequence[Notification]) -> dict[int, ItemNeed]:
    """Return what each of `items` needs from a person, by notification id; an item needing neither is left out."""
    gates = [item for item in items if gate_id_of(item) is not None]
    by_gate = await _gate_needs(session, gates)
    needs: dict[int, ItemNeed] = {}
    for item in items:
        if item.notification_type == NotificationType.TASK_HELD:
            needs[item.id] = _held_need(item)
        elif (gate_id := gate_id_of(item)) and item.run_id and (need := by_gate.get((item.run_id, gate_id))):
            needs[item.id] = need
    return needs
