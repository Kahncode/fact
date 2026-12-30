"""
What a run tells a person, through one best-effort activity: a part of `HumanSteps` (`fact.sdk.human`).

`notify` sends any notification type, once per run and key; `tell` a workflow's own (`self.notify`, a `Script`'s
`notify` event); `notify_prs_ready` the review a change set needs. A notification that cannot be sent is logged, and
the run goes on.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

from temporalio import workflow
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from fact.core.activity_contract import NOTIFY
    from fact.core.activity_inputs import NotifyInput
    from fact.core.enums import NotificationSeverity, NotificationType
    from fact.core.notices import NotificationChat, NotificationIcon
    from fact.core.notification_titles import prs_ready_title, task_name
    from fact.core.step_inputs import StepNotice
    from fact.core.types import PRRef
    from fact.sdk.steering import SteeringSteps

if TYPE_CHECKING:
    from fact.sdk.run import Run

TITLE_MAX_CHARS = 300
KEY_MAX_CHARS = 300  # `NotifyInput` refuses longer: a ValidationError would fail the workflow task


class NotificationSteps(SteeringSteps):
    def __init__(self, run: Run) -> None:
        super().__init__(run)
        self._told = 0  # the workflow's own notifications so far (`tell`)

    @property
    def task_name(self) -> str:
        """What a notification calls the run's task."""
        return task_name(self.run.input.task.key, self.run.input.task.title)

    async def notify(  # noqa: PLR0913 - the notification's fields
        self,
        notification_type: NotificationType,
        title: str,
        body: str = "",
        link: str | None = None,
        key: str = "",
        *,
        severity: NotificationSeverity | None = None,
        held_reason: str | None = None,
        review_reasons: Sequence[str] = (),
        icon: NotificationIcon | None = None,
        chat: NotificationChat | None = None,
    ) -> None:
        """
        Tell a person through a notification, best effort: a failed one is logged, and the run goes on.

        One notification per run and `key` (`notification_type` if empty): calling again with the same one changes nothing.
        `severity` None is the notification type's default. `held_reason` (a `task_held`'s) and `review_reasons` (a
        `prs_ready`'s) say why it asks, for what shows them apart from its text. `icon` and `chat` are a `step_notice`'s.
        """
        run_id = self.run.input.run_id
        spec = NotifyInput(
            run_id=run_id,
            notification_type=notification_type,
            severity=severity,
            title=title[:TITLE_MAX_CHARS],
            body=body,
            link=link or self.run.input.run_url or None,
            dedupe_key=f"{run_id}:{key or notification_type}"[:KEY_MAX_CHARS],
            held_reason=held_reason,
            review_reasons=list(review_reasons) or None,
            icon=icon,
            chat=chat,
        )
        try:
            await self.run.activity(NOTIFY, spec, int)
        except ActivityError as exc:
            workflow.logger.warning("notify failed for %s: %s", spec.dedupe_key, exc.cause or exc)

    async def tell(self, notice: StepNotice, key: str = "") -> None:
        """
        Send a workflow's own notification, a `step_notice`; a dry run sends none.

        `key` is a script event's (its step, attempt and number); without one, each call is a notification of its own,
        numbered in workflow state, so a replay sends none again.
        """
        if self.run.input.dry:
            return
        if not key:
            self._told += 1
            key = f"notice:{self._told}"
        await self.notify(
            NotificationType.STEP_NOTICE,
            notice.title,
            notice.body,
            notice.link,
            key,
            severity=notice.severity,
            icon=notice.icon,
            chat=notice.chat,
        )

    async def notify_prs_ready(
        self, prs: Sequence[PRRef], body: str = "", reasons: Sequence[str] = (), key: str = ""
    ) -> None:
        """
        Tell a person the PRs are ready for review (`prs_ready`), once per run and `key`, with why they need one.

        The first time for a PR, its review is requested on GitHub too (`fact.sdk.review_requests`).
        """
        title = prs_ready_title(self.task_name, prs)
        link = prs[0].url if prs else None
        body = body or ", ".join(pr.url for pr in prs)
        if reasons:
            body += "\n\nWhy a review:\n" + "\n".join(f"- {r}" for r in reasons)
        await self.notify(NotificationType.PRS_READY, title, body, link, key, review_reasons=reasons)
        await self.run.reviews.request_first_reviews(prs)
