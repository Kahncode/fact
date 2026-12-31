"""A notification as the API shows it: its task, its gate and what it needs from a person."""

from datetime import datetime

from fact.api.human_needs import ItemNeed, gate_id_of, human_needs
from fact.core.chat_questions import ChatQuestionOption
from fact.core.enums import INFORMATIONAL_NOTIFICATION_TYPES, HumanNeed
from fact.core.models import Notification, Run
from fact.core.notices import NotificationChat
from fact.core.refusals import Refusal
from pydantic import BaseModel, ConfigDict, computed_field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: str | None
    project_id: int | None
    notification_type: str
    severity: str
    title: str
    body: str
    link: str | None
    created_at: datetime
    read_at: datetime | None
    resolved_at: datetime | None
    dedupe_key: str
    task_key: str | None = None  # the task it is about, which the inbox groups by: its own, else its run's
    gate_id: str | None = None  # a `gate_waiting`'s gate
    held_reason: str | None = None  # a `task_held`'s: why its task is held; None when its sender gave none
    review_reasons: list[str] | None = None  # a `prs_ready`'s: why its PRs need a review; None when none was given
    step_id: str | None = None  # a `secret_scrubbed`'s: the step its run link opens; None: the latest
    icon: str | None = None  # a `step_notice`'s: the icon its workflow chose; None: its severity's
    chat: NotificationChat | None = None  # a `step_notice`'s: the planning chat its button starts
    refusal: Refusal | None = None  # a refused version's class, worker, machine, pool, home SHA, sandbox, file, line
    # what it needs from a person: an action (Done) or an instruction (an answer, a reschedule) (`fact.api.human_needs`)
    human_need: HumanNeed | None = None
    approve_label: str | None = None  # a gate's own names for its two buttons, where its workflow gave them
    decline_label: str | None = None
    options: list[ChatQuestionOption] | None = None  # the answers a gate's question offers; None when it is open

    @computed_field
    @property
    def informs(self) -> bool:
        """Whether it only informs (`INFORMATIONAL_NOTIFICATION_TYPES`): it asks nothing, and reading it resolves it."""
        return self.notification_type in INFORMATIONAL_NOTIFICATION_TYPES


async def notifications_out(session: AsyncSession, *items: Notification) -> list[NotificationOut]:
    """Show the notifications as the API does, each with its task key (its own, else its run's)."""
    run_ids = {n.run_id for n in items if n.run_id and not n.task_key}
    rows = await session.execute(select(Run.id, Run.task_key).where(Run.id.in_(run_ids)))
    keys = dict(rows.all())
    needs = await human_needs(session, items)
    return [
        NotificationOut.model_validate(n).model_copy(
            update={
                "task_key": n.task_key or keys.get(n.run_id or ""),
                "gate_id": gate_id_of(n),
                **needs.get(n.id, ItemNeed())._asdict(),
            }
        )
        for n in items
    ]
